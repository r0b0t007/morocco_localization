"""Naming rules made before « Compteur continu » keep the single counter they were made for (CHW-109).

The field is a fixture, synced after the patches: it is synced here first."""

from frappe.utils.fixtures import sync_fixtures

from morocco_localization.numbering import make_existing_rules_continuous


def execute():
	sync_fixtures("morocco_localization")
	make_existing_rules_continuous()
