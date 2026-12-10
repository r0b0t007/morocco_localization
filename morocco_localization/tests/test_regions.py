from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase

from morocco_localization import regions

SAVEPOINT = "test_regions"

# A tree of its own, so the site's regions and the customers on them are left alone.
COUNTRY = "_Test Maroc"
REST_OF_THE_WORLD = "_Test Reste du monde"
REGIONS = ("_Test Région Nord", "_Test Région Sud")
WIZARD_NAMES = {COUNTRY: "_Test Morocco", REST_OF_THE_WORLD: "_Test Rest Of The World"}


def children(parent):
	return frappe.get_all("Territory", filters={"parent_territory": parent}, pluck="name")


class TestRegions(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.db.savepoint(SAVEPOINT)
		for name, value in (
			("COUNTRY", COUNTRY),
			("REST_OF_THE_WORLD", REST_OF_THE_WORLD),
			("REGIONS", REGIONS),
			("ERPNEXT_NAMES", WIZARD_NAMES),
		):
			patcher = patch.object(regions, name, value)
			patcher.start()
			self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback(save_point=SAVEPOINT)
		super().tearDown()

	def wizard_territory(self, name):
		frappe.get_doc(
			{"doctype": "Territory", "territory_name": name, "parent_territory": regions._root()}
		).insert(ignore_permissions=True)

	def customer(self, territory):
		return frappe.get_doc(
			{"doctype": "Customer", "customer_name": "_Test Région Client", "territory": territory}
		).insert(ignore_permissions=True)

	def test_regions_under_the_country_twice_without_duplicates(self):
		regions.setup_regions()
		regions.setup_regions()
		self.assertTrue(frappe.db.get_value("Territory", COUNTRY, "is_group"))
		self.assertEqual(sorted(children(COUNTRY)), sorted(REGIONS))
		for region in REGIONS:
			self.assertFalse(frappe.db.get_value("Territory", region, "is_group"))
		self.assertEqual(
			frappe.db.get_value("Territory", REST_OF_THE_WORLD, "parent_territory"), regions._root()
		)

	def test_wizard_country_is_renamed_with_its_customers(self):
		self.wizard_territory("_Test Morocco")
		customer = self.customer("_Test Morocco")
		regions.setup_regions()
		self.assertFalse(frappe.db.exists("Territory", "_Test Morocco"))
		self.assertTrue(frappe.db.get_value("Territory", COUNTRY, "is_group"))
		self.assertEqual(sorted(children(COUNTRY)), sorted(REGIONS))
		self.assertEqual(frappe.db.get_value("Customer", customer.name, "territory"), COUNTRY)

	def test_wizard_territories_deleted_when_unused_kept_when_used(self):
		regions.setup_regions()
		self.wizard_territory("_Test Morocco")
		self.wizard_territory("_Test Rest Of The World")
		self.customer("_Test Rest Of The World")
		messages = len(frappe.local.message_log)
		regions.setup_regions()
		self.assertFalse(frappe.db.exists("Territory", "_Test Morocco"))
		self.assertTrue(frappe.db.exists("Territory", "_Test Rest Of The World"))
		# Keeping it is not an error: no « cannot delete » message for the user.
		self.assertEqual(len(frappe.local.message_log), messages)

	def test_wizard_names_are_looked_up_in_the_site_language(self):
		frappe.db.set_single_value("System Settings", "language", "fr")
		# A stand-in French translation: test sites may have no compiled translations.
		french = {"Rest Of The World": "Reste du monde"}

		def translate(msg, lang=None, context=None):
			return french.get(msg, msg) if lang == "fr" else msg

		with patch.object(regions, "_", side_effect=translate):
			self.assertIn("Reste du monde", regions._wizard_names("Rest Of The World"))

	def test_wizard_never_fails_on_the_regions(self):
		errors = frappe.db.count("Error Log")
		with patch.object(regions, "setup_regions", side_effect=frappe.ValidationError):
			regions.after_setup_wizard({})
		self.assertEqual(frappe.db.count("Error Log"), errors + 1)
