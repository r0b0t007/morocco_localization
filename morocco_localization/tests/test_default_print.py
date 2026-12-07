"""« Facture Maroc » as the default print of sales invoices, behind a settings switch (CHW-104)."""

import frappe
from frappe.tests import IntegrationTestCase

from morocco_localization.default_print import (
	DOCTYPE,
	FORMAT,
	SETTINGS,
	SWITCH,
	apply_default_print_format,
	set_default,
)

OTHER_FORMAT = "_Test Facture ML Autre"


def default_format() -> str | None:
	return frappe.get_meta(DOCTYPE).default_print_format


class TestDefaultPrint(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Print Format", OTHER_FORMAT):
			frappe.get_doc(
				{
					"doctype": "Print Format",
					"name": OTHER_FORMAT,
					"doc_type": DOCTYPE,
					"module": "Morocco Localization",
					"print_format_type": "Jinja",
					"custom_format": 1,
					"html": "<p>{{ doc.name }}</p>",
					"standard": "No",
				}
			).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache(SETTINGS, SETTINGS)
		frappe.clear_cache(doctype=DOCTYPE)
		super().tearDown()

	def switch(self, value: int):
		frappe.db.set_single_value(SETTINGS, SWITCH, value)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def test_the_switch_makes_it_the_default_and_a_migrate_sets_it_again(self):
		self.switch(1)
		apply_default_print_format()
		self.assertEqual(default_format(), FORMAT)
		# ERPNext's install (or a hand change) sets another default: the next migrate puts it back
		set_default(OTHER_FORMAT)
		apply_default_print_format()
		self.assertEqual(default_format(), FORMAT)
		self.assertEqual(
			frappe.db.count("Property Setter", {"doc_type": DOCTYPE, "property": "default_print_format"}), 1
		)

	def test_switched_off_the_previous_default_is_left_alone_or_erpnext_comes_back(self):
		self.switch(0)
		set_default(OTHER_FORMAT)
		apply_default_print_format()
		self.assertEqual(default_format(), OTHER_FORMAT)

		self.switch(1)
		apply_default_print_format()
		self.switch(0)
		apply_default_print_format()
		self.assertNotEqual(default_format(), FORMAT)
		if frappe.db.exists("Print Format", "Sales Invoice Classic"):
			self.assertEqual(default_format(), "Sales Invoice Classic")

	def test_saving_the_settings_applies_the_switch(self):
		settings = frappe.get_single(SETTINGS)
		settings.set(SWITCH, 1)
		settings.save(ignore_permissions=True)
		self.assertEqual(default_format(), FORMAT)

	def test_a_disabled_format_is_refused_and_logged(self):
		frappe.db.set_value("Print Format", FORMAT, "disabled", 1)
		settings = frappe.get_single(SETTINGS)
		settings.set(SWITCH, 1)
		with self.assertRaises(frappe.ValidationError):
			settings.save(ignore_permissions=True)

		self.switch(1)
		set_default(OTHER_FORMAT)
		logs = frappe.db.count("Error Log")
		apply_default_print_format()
		self.assertEqual(default_format(), OTHER_FORMAT)
		self.assertEqual(frappe.db.count("Error Log"), logs + 1)
