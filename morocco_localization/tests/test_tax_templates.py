"""ERPNext's « Morroco VAT » tax templates renamed « Morocco VAT » (CHW-102), their tax rows labelled
in French (CHW-109). Fictional company, rolled back after each test."""

from unittest.mock import patch

import frappe
from frappe.model.rename_doc import rename_doc
from frappe.tests import IntegrationTestCase

from morocco_localization import tax_templates
from morocco_localization.tax_templates import DOCTYPES, TAX_ROWS, fix_tax_descriptions, fix_template_names

COMPANY = "_Test Société TVA ML"
ABBR = "_TSTM"


class TestTaxTemplates(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(frappe.db.rollback)
		# A new company makes its warehouses; ERPNext's setup wizard creates this type, a CI site has none.
		if not frappe.db.exists("Warehouse Type", "Transit"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": COMPANY,
				"abbr": ABBR,
				"default_currency": "MAD",
				"country": "Morocco",
				"chart_of_accounts": "Standard",
			}
		).insert(ignore_permissions=True)

	def templates(self, doctype):
		return {
			row.name: row.title for row in frappe.get_all(doctype, {"company": COMPANY}, ["name", "title"])
		}

	def assert_spelled_right(self):
		for doctype in DOCTYPES:
			with self.subTest(doctype=doctype):
				self.assertEqual(
					self.templates(doctype),
					{
						f"Morocco VAT 20% - {ABBR}": "Morocco VAT 20%",
						f"Morocco VAT 10% - {ABBR}": "Morocco VAT 10%",
					},
				)
				if doctype != "Item Tax Template":
					self.assertEqual(frappe.db.count(doctype, {"company": COMPANY, "is_default": 1}), 1)

	def misspell(self, doctype, rate):
		name = rename_doc(
			doctype,
			f"Morocco VAT {rate}% - {ABBR}",
			f"Morroco VAT {rate}% - {ABBR}",
			ignore_permissions=True,
			show_alert=False,
			rebuild_search=False,
		)
		frappe.db.set_value(doctype, name, "title", f"Morroco VAT {rate}%")
		return name

	def test_a_new_company_gets_the_country_spelled_right(self):
		self.assert_spelled_right()

	def test_templates_made_before_are_renamed_with_their_links(self):
		for doctype in DOCTYPES:
			self.misspell(doctype, 10)
		rule = frappe.get_doc(
			{
				"doctype": "Tax Rule",
				"tax_type": "Sales",
				"company": COMPANY,
				"sales_tax_template": f"Morroco VAT 10% - {ABBR}",
			}
		).insert(ignore_permissions=True)
		fix_template_names(COMPANY)
		self.assert_spelled_right()
		self.assertEqual(
			frappe.db.get_value("Tax Rule", rule.name, "sales_tax_template"), f"Morocco VAT 10% - {ABBR}"
		)

	def test_the_default_template_button_refuses_when_they_exist(self):
		accounts = frappe.db.count("Account", {"company": COMPANY})
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Company", COMPANY).create_default_tax_template()
		self.assert_spelled_right()
		self.assertEqual(frappe.db.count("Account", {"company": COMPANY}), accounts)

	def test_the_default_template_button_makes_them_spelled_right(self):
		for doctype in DOCTYPES:
			for name in self.templates(doctype):
				frappe.delete_doc(doctype, name, force=True)
		frappe.get_doc("Company", COMPANY).create_default_tax_template()
		self.assert_spelled_right()

	def duplicate(self, doctype, title, **values):
		copy = frappe.copy_doc(frappe.get_doc(doctype, f"Morocco VAT 20% - {ABBR}"))
		copy.title = title
		copy.update(values)
		return copy.insert(ignore_permissions=True)

	def test_a_duplicate_is_merged_with_its_links_and_default(self):
		doctype = "Sales Taxes and Charges Template"
		copy = self.duplicate(doctype, "Morroco VAT 20%", is_default=1)  # the target is no longer default
		rule = frappe.get_doc(
			{"doctype": "Tax Rule", "tax_type": "Sales", "company": COMPANY, "sales_tax_template": copy.name}
		).insert(ignore_permissions=True)
		fix_template_names(COMPANY)
		self.assertFalse(frappe.db.exists(doctype, copy.name))
		self.assertEqual(
			frappe.db.get_value("Tax Rule", rule.name, "sales_tax_template"), f"Morocco VAT 20% - {ABBR}"
		)
		self.assertTrue(frappe.db.get_value(doctype, f"Morocco VAT 20% - {ABBR}", "is_default"))
		self.assert_spelled_right()

	def test_a_duplicate_with_other_rows_is_not_merged(self):
		# A template made by hand under the correct name, with other rows: a person decides.
		doctype = "Sales Taxes and Charges Template"
		target = frappe.get_doc(doctype, f"Morocco VAT 20% - {ABBR}")
		target.taxes[0].rate = 14
		target.save(ignore_permissions=True)
		copy = self.duplicate(doctype, "Morroco VAT 20%", is_default=0)
		copy.taxes[0].rate = 20
		copy.save(ignore_permissions=True)
		fix_template_names(COMPANY)
		self.assertTrue(frappe.db.exists(doctype, copy.name))
		self.assertEqual(
			frappe.get_all("Sales Taxes and Charges", {"parent": target.name}, pluck="rate"), [14]
		)
		self.assertTrue(frappe.db.exists("Error Log", {"method": ("like", f"%{copy.name}%")}))

	def test_a_title_in_capitals_is_left_alone(self):
		doctype = "Sales Taxes and Charges Template"
		copy = self.duplicate(doctype, "MORROCO VAT 7%", is_default=0)
		fix_template_names(COMPANY)
		self.assertTrue(frappe.db.exists(doctype, copy.name))

	def test_a_failure_is_logged_and_the_others_go_on(self):
		for doctype in DOCTYPES:
			self.misspell(doctype, 10)
		failing = "Sales Taxes and Charges Template"
		fix = tax_templates._fix

		def fix_or_fail(doctype, *args):
			if doctype == failing:
				raise frappe.ValidationError
			fix(doctype, *args)

		with patch.object(tax_templates, "_fix", side_effect=fix_or_fail):
			fix_template_names(COMPANY)
		self.assertTrue(frappe.db.exists(failing, f"Morroco VAT 10% - {ABBR}"))
		self.assertTrue(frappe.db.exists("Error Log", {"method": ("like", f"%Morroco VAT 10% - {ABBR}%")}))
		self.assertTrue(frappe.db.exists("Item Tax Template", f"Morocco VAT 10% - {ABBR}"))

	def test_a_company_saved_without_a_change_of_country_is_left_alone(self):
		self.misspell("Item Tax Template", 10)
		frappe.get_doc("Company", COMPANY).save(ignore_permissions=True)
		self.assertTrue(frappe.db.exists("Item Tax Template", f"Morroco VAT 10% - {ABBR}"))

	def tax_rows(self):
		"""Description of each tax row of the company's sales and purchase templates."""
		return {
			child: {
				row.parent: row.description
				for row in frappe.get_all(
					child,
					{
						"parent": (
							"in",
							list(self.templates(f"{child.split()[0]} Taxes and Charges Template")),
						)
					},
					["parent", "description"],
				)
			}
			for child in TAX_ROWS
		}

	def test_a_new_company_gets_french_tax_labels(self):
		for child, rows in self.tax_rows().items():
			self.assertEqual(
				rows,
				{f"Morocco VAT 20% - {ABBR}": "TVA 20 %", f"Morocco VAT 10% - {ABBR}": "TVA 10 %"},
				child,
			)

	def test_english_labels_become_french_on_drafts_only(self):
		child = "Sales Taxes and Charges"
		draft, submitted = (
			frappe.db.get_value(child, {"parent": f"Morocco VAT {rate}% - {ABBR}"}) for rate in (20, 10)
		)
		frappe.db.set_value(child, draft, "description", "VAT 20% @ 20.0")
		# a submitted document's row, as the condition sees it
		frappe.db.set_value(child, submitted, {"description": "VAT 10% @ 10.0", "docstatus": 1})
		fix_tax_descriptions("_Test another company")
		self.assertEqual(frappe.db.get_value(child, draft, "description"), "VAT 20% @ 20.0")
		fix_tax_descriptions(COMPANY)
		self.assertEqual(frappe.db.get_value(child, draft, "description"), "TVA 20 %")
		self.assertEqual(frappe.db.get_value(child, submitted, "description"), "VAT 10% @ 10.0")

	def test_a_row_whose_rate_changed_keeps_its_label(self):
		child = "Sales Taxes and Charges"
		row = frappe.db.get_value(child, {"parent": f"Morocco VAT 20% - {ABBR}"})
		frappe.db.set_value(child, row, {"description": "VAT 20% @ 20.0", "rate": 14})
		fix_tax_descriptions(COMPANY)
		self.assertEqual(frappe.db.get_value(child, row, "description"), "VAT 20% @ 20.0")

	def test_a_company_of_another_country_is_left_alone(self):
		child = "Sales Taxes and Charges"
		row = frappe.db.get_value(child, {"parent": f"Morocco VAT 20% - {ABBR}"})
		frappe.db.set_value(child, row, "description", "VAT 20% @ 20.0")
		frappe.db.set_value("Company", COMPANY, "country", "France")
		fix_tax_descriptions()
		self.assertEqual(frappe.db.get_value(child, row, "description"), "VAT 20% @ 20.0")

	def test_a_label_typed_by_hand_is_kept(self):
		child = "Purchase Taxes and Charges"
		row = frappe.db.get_value(child, {"parent": f"Morocco VAT 20% - {ABBR}"})
		frappe.db.set_value(child, row, "description", "TVA facturée 20 %")
		fix_tax_descriptions()
		self.assertEqual(frappe.db.get_value(child, row, "description"), "TVA facturée 20 %")
