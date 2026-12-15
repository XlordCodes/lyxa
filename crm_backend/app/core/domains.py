# app/core/domains.py
"""
The company behind an email address, and the addresses that have no company.

Two jobs, both of which get a CRM into trouble when done naively:

``domain_of`` turns an address into the domain a company record keys on. It is
the registrable domain, not the host: ``info.example.co.in`` and
``example.co.in`` are one firm, and a CRM that files them as two has split one
customer into two and will do it again next month.

``is_freemail`` answers the question that stops the other common failure. If
gmail.com were a company, one import of five hundred personal addresses would
create a customer called "gmail.com" with five hundred contacts, and every report
grouped by company would be wrong from then on. Those addresses are left for a
person to place.
"""

from typing import Optional

#: Addresses that belong to a person, not to a firm. Not exhaustive on purpose:
#: the big providers and the ones this product's customers actually use. A domain
#: missing from here is treated as a company, which is the recoverable mistake.
FREEMAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.in",
    "hotmail.com", "outlook.com", "live.com", "msn.com", "aol.com",
    "icloud.com", "me.com", "mac.com", "proton.me", "protonmail.com",
    "zoho.com", "yandex.com", "mail.com", "gmx.com", "rediffmail.com",
}

#: Second-level labels that are part of the suffix, not of the name: in
#: ``example.co.in`` the company is ``example``, not ``co``.
MULTI_LABEL_SUFFIXES = {
    "co.in", "co.uk", "co.jp", "co.nz", "co.za", "co.id", "co.th", "co.kr",
    "com.au", "com.br", "com.mx", "com.sg", "com.tr", "com.cn", "com.hk",
    "com.my", "com.ph", "com.pk", "com.sa", "com.ar", "com.co",
    "net.au", "org.uk", "ac.uk", "gov.in", "net.in", "org.in", "firm.in",
    "gen.in", "ind.in", "nic.in", "res.in",
}


def domain_of(email: Optional[str]) -> Optional[str]:
    """
    The registrable domain of an address, lowercased, or None.

    ``None`` rather than a guess when there is no address or no dot in it: an
    invented domain is a company record that will never be found again.
    """
    if not email or "@" not in email:
        return None
    host = email.rsplit("@", 1)[1].strip().lower().rstrip(".")
    if "." not in host:
        return None
    return registrable(host)


def registrable(host: str) -> str:
    """``info.example.co.in`` -> ``example.co.in``."""
    host = (host or "").strip().lower().strip(".")
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    suffix = ".".join(labels[-2:])
    if suffix in MULTI_LABEL_SUFFIXES and len(labels) >= 3:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_freemail(domain: Optional[str]) -> bool:
    """Whether this domain is a person's mailbox rather than a firm."""
    if not domain:
        return True
    return registrable(domain) in FREEMAIL


def company_domain_for(email: Optional[str]) -> Optional[str]:
    """The domain worth linking a company on, or None for a personal address."""
    domain = domain_of(email)
    if domain is None or is_freemail(domain):
        return None
    return domain
