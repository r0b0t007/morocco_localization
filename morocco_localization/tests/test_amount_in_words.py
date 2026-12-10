"""Amounts in words in French (CHW-104)."""

from unittest.mock import patch

from frappe.tests import IntegrationTestCase

from morocco_localization import amount_in_words
from morocco_localization.amount_in_words import montant_en_lettres


class TestAmountInWords(IntegrationTestCase):
	def check(self, cases, currency="MAD"):
		for amount, words in cases:
			with self.subTest(amount=amount):
				self.assertEqual(montant_en_lettres(amount, currency), words)

	def test_units_agree_with_the_number(self):
		self.check(
			[
				(0, "zéro dirham"),
				(1, "un dirham"),
				(1.5, "un dirham et cinquante centimes"),
				(2, "deux dirhams"),
				(0.01, "un centime"),
				(0.99, "quatre-vingt-dix-neuf centimes"),
				(21, "vingt et un dirhams"),
			]
		)

	def test_traditional_spelling_keeps_its_hyphens_and_plurals(self):
		self.check(
			[
				(71, "soixante et onze dirhams"),
				(80, "quatre-vingts dirhams"),
				(81, "quatre-vingt-un dirhams"),
				(200.80, "deux cents dirhams et quatre-vingts centimes"),
				(201, "deux cent un dirhams"),
				(280000, "deux cent quatre-vingt mille dirhams"),
				(
					12345.67,
					"douze mille trois cent quarante-cinq dirhams et soixante-sept centimes",
				),
			]
		)

	def test_exact_millions_take_de(self):
		self.check(
			[
				(1000000, "un million de dirhams"),
				(2000000, "deux millions de dirhams"),
				(3000000000, "trois milliards de dirhams"),
				(1000200, "un million deux cents dirhams"),
				(1000000.5, "un million de dirhams et cinquante centimes"),
			]
		)

	def test_sign_and_rounding(self):
		self.check(
			[
				(-150, "cent cinquante dirhams"),
				(0.1 + 0.2, "trente centimes"),
				(0.005, "un centime"),
				(1.999, "deux dirhams"),
				("1200.10", "mille deux cents dirhams et dix centimes"),
				(None, "zéro dirham"),
			]
		)

	def test_other_currencies(self):
		self.check([(1.01, "un euro et un centime"), (2, "deux euros")], "EUR")
		self.check([(1.25, "un dollar et vingt-cinq cents")], "USD")

	def test_cents_are_never_dropped(self):
		with patch.object(amount_in_words, "currency_words", return_value=("xyz", "xyz", "", "", 100)):
			self.assertEqual(montant_en_lettres(12.5, "XYZ"), "douze xyz et 50/100")

	def test_feminine_currency(self):
		self.check(
			[
				(1, "une livre sterling"),
				(21, "vingt et une livres sterling"),
				(81, "quatre-vingt-une livres sterling"),
				(11, "onze livres sterling"),
				(1.01, "une livre sterling et un penny"),
				(1000000, "un million de livres sterling"),
			],
			"GBP",
		)

	def test_currency_missing_from_the_table_reads_by_its_code(self):
		# XTS, ISO's code for tests: no site has it, so its fraction is the default hundredth. (A real
		# code such as XOF takes its Currency record's fraction, which differs between sites.)
		self.assertEqual(montant_en_lettres(1200.5, "XTS"), "mille deux cents XTS et 50/100")
