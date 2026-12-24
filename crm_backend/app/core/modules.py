# app/core/modules.py
"""
Module: Workspace Modules
Context: Core Architecture

What a workspace actually uses, as a small closed list.

A supermarket does not run a sales pipeline, and a consultancy does not track
stock. Before this, every workspace got every screen and every endpoint, so a
retailer's assistant could answer questions about a pipeline they do not have,
and their analytics counted deals that will never exist. A module is the unit of
"this product, for this business".

Two rules decide the shape of this file:

- **One list, named once.** Routes, exports, analytics and the assistant's tools
  all point at these names, so a module cannot exist in the API and be missing
  from the assistant.
- **Absent, not hidden.** A disabled module's routes answer 404. Hiding a nav
  entry is a UI decision; closing the API is the product decision, and it is the
  one that has to hold when someone calls the endpoint directly.

``contacts`` is not a module. A CRM without customers is a different product, and
making it switchable would only produce a workspace that cannot work.
"""

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class Module:
    name: str
    label: str
    description: str


MODULES: Tuple[Module, ...] = (
    Module(
        "inbox",
        "Inbox",
        "WhatsApp conversations, replies and the assistant's suggestions for them.",
    ),
    Module(
        "leads",
        "Leads",
        "Enquiries before they become customers, and converting them.",
    ),
    Module(
        "deals",
        "Pipeline and deals",
        "Deals, their stages, and the pipeline view over them.",
    ),
    Module(
        "finance",
        "Finance",
        "Invoices, payments and what a customer still owes.",
    ),
    Module(
        "inventory",
        "Inventory",
        "Products, stock levels and stock movements.",
    ),
    Module(
        "campaigns",
        "Campaigns",
        "Bulk WhatsApp and email sends to a list of customers.",
    ),
    Module(
        "activity",
        "Activity capture",
        "Forwarded email, calendar events, pasted notes and call transcripts.",
    ),
)

MODULE_NAMES: Tuple[str, ...] = tuple(module.name for module in MODULES)
MODULES_BY_NAME: Dict[str, Module] = {module.name: module for module in MODULES}

#: The always-on part of the product, listed so "everything" is a computed fact.
CORE = ("contacts",)


def is_known(name: str) -> bool:
    """Whether this is a module name the product has."""
    return name in MODULES_BY_NAME


def label(name: str) -> str:
    """What a module is called on a screen, or the name itself when it is not one."""
    module = MODULES_BY_NAME.get(name)
    return module.label if module else name


#: Two starting points, because "which modules do you want" is a hard question
#: to answer from an empty list and an easy one to answer from a shape that
#: already exists.
PROFILES: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "full": {
        "label": "Everything",
        "description": "Every module: leads, pipeline, deals, finance, inventory, campaigns and activity capture.",
        "enabled": MODULE_NAMES,
        "disabled": (),
    },
    "retail": {
        "label": "Retail",
        "description": "A shop: customers, conversations, invoices, stock and campaigns. No leads, no pipeline, no deals.",
        "enabled": ("inbox", "finance", "inventory", "campaigns", "activity"),
        "disabled": ("leads", "deals"),
    },
}
