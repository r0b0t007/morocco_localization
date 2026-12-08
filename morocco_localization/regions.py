"""Morocco's twelve regions as Territories, the « Région » of customers and sales documents (CHW-109).

Created by code, not fixtures: they go under the site's root territory, whose name the setup wizard
translates (and which a site without the wizard lacks), so a fixture naming the parent could not be
imported everywhere.

A new site is set up after the setup wizard, not at install: the apps are installed first, and the
wizard then creates the root in its own language. Set up at install, the root would be English and
the wizard's French root would land under it.

The wizard adds two territories of its own: the company's country, named after its Country record
(« Morocco »), and « Rest Of The World » (translated). They become « Maroc » and « Reste du monde »:
renamed when the French one does not exist yet, so the records that point to them follow; deleted
when it does and nothing uses them. One still in use stays until its records are moved.
"""

import frappe
from frappe import _
from frappe.model.rename_doc import rename_doc
from frappe.utils.nestedset import NestedSetChildExistsError

COUNTRY = "Maroc"
REST_OF_THE_WORLD = "Reste du monde"

# The 2015 regional division.
REGIONS = (
	"Tanger-Tétouan-Al Hoceïma",
	"L'Oriental",
	"Fès-Meknès",
	"Rabat-Salé-Kénitra",
	"Béni Mellal-Khénifra",
	"Casablanca-Settat",
	"Marrakech-Safi",
	"Drâa-Tafilalet",
	"Souss-Massa",
	"Guelmim-Oued Noun",
	"Laâyoune-Sakia El Hamra",
	"Dakhla-Oued Ed-Dahab",
)

# The wizard's names, in English; they are also looked up in the site's language.
ERPNEXT_NAMES = {COUNTRY: "Morocco", REST_OF_THE_WORLD: "Rest Of The World"}


def after_install() -> None:
	"""On a new site the wizard has not run yet: it sets up the regions when it is done."""
	if frappe.is_setup_complete():
		setup_regions()


def after_setup_wizard(args=None) -> None:
	# An error here would roll the whole wizard back, company and chart of accounts included: log it
	# instead. The regions can then be set up from the console with setup_regions().
	frappe.db.savepoint("setup_regions")
	try:
		setup_regions()
	except Exception:
		frappe.db.rollback(save_point="setup_regions")
		frappe.log_error("Régions du Maroc non créées")


def setup_regions() -> None:
	"""Runs after the setup wizard, at install on a site already set up, and once through a patch on a
	site installed before. A region that exists, renamed or moved by hand, is left as it is."""
	root = _root()
	country = _french_territory(COUNTRY, root)
	if not frappe.db.get_value("Territory", country, "is_group"):
		# Customers already on the country keep it until they are given a region: the customer form
		# only offers regions.
		doc = frappe.get_doc("Territory", country)
		doc.is_group = 1
		doc.save(ignore_permissions=True)
	for region in REGIONS:
		if frappe.db.exists("Territory", region):
			continue
		frappe.get_doc(
			{"doctype": "Territory", "territory_name": region, "parent_territory": country}
		).insert(ignore_permissions=True)
	_french_territory(REST_OF_THE_WORLD, root)


def _root() -> str:
	root = frappe.db.get_value("Territory", {"is_group": 1, "parent_territory": ("is", "not set")}, "name")
	if root:
		return root
	# A site without the wizard (CI).
	return (
		frappe.get_doc({"doctype": "Territory", "territory_name": _("All Territories"), "is_group": 1})
		.insert(ignore_permissions=True)
		.name
	)


def _french_territory(name: str, root: str) -> str:
	wizard_names = _wizard_names(ERPNEXT_NAMES[name]) - {name}
	if frappe.db.exists("Territory", name):
		for wizard_name in wizard_names:
			_delete_if_unused(wizard_name)
		return name
	for wizard_name in wizard_names:
		if frappe.db.exists("Territory", wizard_name):
			rename_doc("Territory", wizard_name, name, ignore_permissions=True, show_alert=False)
			return name
	frappe.get_doc({"doctype": "Territory", "territory_name": name, "parent_territory": root}).insert(
		ignore_permissions=True
	)
	return name


def _wizard_names(english: str) -> set[str]:
	language = frappe.db.get_single_value("System Settings", "language") or "en"
	return {english, _(english, lang=language)}


# What delete_doc raises for a record still in use or with records under it.
_KEPT = (frappe.LinkExistsError, NestedSetChildExistsError)


def _delete_if_unused(name: str) -> None:
	if not frappe.db.exists("Territory", name):
		return
	# Links (customer, pricing rule, settings...) and territories under it are found by delete_doc:
	# keep the territory.
	frappe.db.savepoint("remove_territory")
	try:
		frappe.delete_doc("Territory", name, ignore_permissions=True)
	except _KEPT:
		frappe.db.rollback(save_point="remove_territory")
		frappe.clear_last_message()
