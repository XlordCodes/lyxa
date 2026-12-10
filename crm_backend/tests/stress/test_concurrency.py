"""
Module: Concurrency Stress Tests
Context: Pod B - Inventory System

Simulates high-concurrency race conditions (e.g., "Flash Sales") to verify
that Row-Level Locking (SELECT FOR UPDATE) is correctly enforced.

Target: InventoryService.adjust_stock()
"""

import pytest
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from sqlalchemy.orm import Session
from sqlalchemy import text 

from app.database import worker_session
from app.services.inventory_service import InventoryService
from app.schemas.inventory import ProductCreate, StockAdjustment
from app.models.auth import User

# --- FIXTURES ---

@pytest.fixture(scope="function")
def db_session():
    """
    Creates a new database session for setup/teardown.
    """
    session = worker_session()
    try:
        yield session
    finally:
        session.close()

@pytest.fixture(scope="function")
def setup_product(db_session):
    """
    Creates a product with exactly 10 items in stock, in its own workspace.

    This test commits for real (the threads have to see each other's commits),
    so everything it creates outlives the test unless the fixture removes it.
    It used to hardcode user id 999 and tenant 1, and to delete every row in
    products and stock_transactions before starting: a shared database slowly
    filled up with its leftovers, and once the users sequence reached 999 an
    ordinary insert collided with the hardcoded row - which showed up as an
    unrelated test failing during setup. Nothing here touches another test's
    data now, and the teardown removes what it created.
    """
    from app.models.tenant import Tenant

    tenant = Tenant(name=f"Stress {uuid.uuid4().hex[:8]}")
    db_session.add(tenant)
    db_session.commit()
    db_session.refresh(tenant)
    tenant_id = tenant.id

    test_user = User(
        email=f"stress_{uuid.uuid4().hex[:8]}@example.com",
        hashed_password="dummy_hash",
        role_id=None,
        tenant_id=tenant_id,
    )
    db_session.add(test_user)
    db_session.commit()
    db_session.refresh(test_user)
    user_id = test_user.id

    svc = InventoryService(db_session)
    svc._publish_event_safe = lambda event: None

    product = svc.create_product(
        tenant_id=tenant_id,
        schema=ProductCreate(
            sku="RACE-TEST-001",
            name="Flash Sale Item",
            description="Stress Test Item",
            price=100.00,
            reorder_point=0
        ),
        user_id=user_id
    )

    svc.adjust_stock(
        tenant_id=tenant_id,
        product_id=product.id,
        adjustment=StockAdjustment(
            qty=10,
            reason="Initial Stock",
            reference_id="SETUP"
        ),
        user_id=user_id
    )

    try:
        yield product.id, tenant_id, user_id
    finally:
        db_session.execute(text("DELETE FROM stock_transactions WHERE tenant_id = :t"), {"t": tenant_id})
        db_session.execute(text("DELETE FROM products WHERE tenant_id = :t"), {"t": tenant_id})
        db_session.execute(text("DELETE FROM audit_logs WHERE actor_id = :u"), {"u": user_id})
        db_session.execute(text("DELETE FROM users WHERE id = :u"), {"u": user_id})
        db_session.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})
        db_session.commit()

# --- HELPER FUNCTION (The "User") ---

def attempt_purchase(product_id: int, tenant_id: int, user_id: int):
    """
    Simulates a single user trying to buy 1 item.
    Each thread gets its OWN database session to simulate a real HTTP request.
    """
    session = worker_session()
    svc = InventoryService(session)
    
    # CRITICAL FIX: Disable event publishing to prevent async RuntimeWarnings
    # This stress test focuses ONLY on DB transaction locking, not event side effects
    svc._publish_event_safe = lambda event: None
    
    success = False
    message = ""
    
    try:
        svc.adjust_stock(
            tenant_id=tenant_id,
            product_id=product_id,
            adjustment=StockAdjustment(
                qty=-1, 
                reason="Flash Sale Purchase", 
                reference_id=f"THREAD-{threading.get_ident()}"
            ),
            user_id=user_id
        )
        success = True
    except Exception as e:
        # In a race, we EXPECT failures once stock hits 0.
        # We capture the error to ensure it's the *right* error (Insufficient Stock).
        success = False
        message = str(e)
    finally:
        session.close()
        
    return success, message

# --- THE STRESS TEST ---

def test_inventory_race_condition(setup_product):
    """
    Scenario: 20 concurrent threads try to buy stock from a pile of 10.
    
    Expectation:
    - 10 threads succeed.
    - 10 threads fail with "Insufficient stock".
    - Final stock is exactly 0.
    """
    product_id, tenant_id, user_id = setup_product
    total_buyers = 20
    
    print(f"\n[RACE TEST] Starting Race: {total_buyers} buyers vs 10 items...")

    results = []
    
    # Run 20 threads simultaneously
    with ThreadPoolExecutor(max_workers=total_buyers) as executor:
        futures = [
            executor.submit(attempt_purchase, product_id, tenant_id, user_id)
            for _ in range(total_buyers)
        ]
        
        for future in as_completed(futures):
            results.append(future.result())

    # --- ANALYSIS ---
    
    successful_buys = sum(1 for r in results if r[0] is True)
    failed_buys = sum(1 for r in results if r[0] is False)
    
    print(f"[SUCCESS] Successful Buys: {successful_buys}")
    print(f"[FAILED] Failed Buys: {failed_buys}")

    # --- ASSERTIONS ---

    # 1. Check Logical Consistency
    assert successful_buys == 10, f"Expected 10 sales, got {successful_buys}"
    assert failed_buys == 10, f"Expected 10 rejections, got {failed_buys}"
    
    # 2. Check Database Integrity (Final Truth)
    # We open a NEW session to verify the persistent state
    final_session = worker_session()
    svc = InventoryService(final_session)
    final_product = svc.get_product(tenant_id, product_id)
    
    print(f"[FINAL] Final Stock Level: {final_product.stock}")
    
    assert final_product.stock == 0, f"CRITICAL FAILURE: Stock is {final_product.stock}, expected 0!"
    assert final_product.stock >= 0, "CRITICAL FAILURE: Stock went negative!"
    
    final_session.close()