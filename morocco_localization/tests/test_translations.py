"""French words ERPNext leaves untranslated (CHW-109).

ERPNext 16.63 dropped « Company » from its French file (16.61 had it): the client type list showed
it in English next to « Individuel » and « Partenariat »."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.translate import get_translation_dict_from_file

FR_FILE = frappe.get_app_path("morocco_localization", "translations", "fr.csv")


class TestTranslations(IntegrationTestCase):
	def test_the_file_reads(self):
		translations = get_translation_dict_from_file(FR_FILE, "fr", "morocco_localization", throw=True)
		self.assertEqual(translations.get("Company"), "Société")

	def test_a_french_user_sees_societe(self):
		# What the user gets, whatever ERPNext's release or an app installed later says.
		lang = frappe.local.lang
		self.addCleanup(setattr, frappe.local, "lang", lang)
		frappe.local.lang = "fr"
		frappe.translate.clear_cache()
		self.addCleanup(frappe.translate.clear_cache)
		self.assertEqual(frappe._("Company"), "Société")
