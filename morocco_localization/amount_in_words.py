"""Amounts in words, in French, as invoices write them (CHW-104).

"Arrêtée la présente facture à la somme de douze mille trois cent quarante-cinq dirhams et
soixante-sept centimes." Frappe's money_in_words follows the user's language, writes the currency
code first ("MAD Douze Mille..."), capitalises every word and replaces the hyphens with spaces
("quatre vingt dix"): not what a French invoice says.

The numbers come from num2words (a Frappe dependency), traditional spelling: quatre-vingts and
deux cents take an s when they end the number, vingt et un, mille never varies. Then the currency:
plural from two units ("un dirham", "deux dirhams", "zéro dirham"), "de" after an exact million or
milliard ("un million de dirhams"), and the cents after "et".
"""

import re
from decimal import ROUND_HALF_UP, Decimal

import frappe
from frappe.utils import cint

# Currency names in French: (singular, plural, fraction singular, fraction plural).
CURRENCY_WORDS = {
	"MAD": ("dirham", "dirhams", "centime", "centimes"),
	"EUR": ("euro", "euros", "centime", "centimes"),
	"USD": ("dollar", "dollars", "cent", "cents"),
	"GBP": ("livre sterling", "livres sterling", "penny", "pence"),
	"CHF": ("franc suisse", "francs suisses", "centime", "centimes"),
	"CAD": ("dollar canadien", "dollars canadiens", "cent", "cents"),
	"CNY": ("yuan", "yuans", "fen", "fen"),
	"AED": ("dirham émirien", "dirhams émiriens", "fils", "fils"),
}
# Currencies whose name is feminine: "une livre sterling", "vingt et une livres sterling".
FEMININE = {"GBP"}


def number_in_words(number: int) -> str:
	from num2words import num2words

	return num2words(int(number), lang="fr")


def currency_words(currency: str | None) -> tuple[str, str, str, str, int]:
	"""Names of the currency and its fraction, and the number of fraction units (100)."""
	units = (
		frappe.get_cached_value("Currency", currency, "fraction_units")
		if currency and frappe.db.exists("Currency", currency)
		else None
	)
	units = cint(units) if units is not None else 100
	if currency in CURRENCY_WORDS:
		return (*CURRENCY_WORDS[currency], units or 100)
	# Unknown to the table: the Currency record names it in English. Its code instead, and the
	# cents in figures ("mille deux cents XOF et 50/100").
	return currency or "", currency or "", "", "", units


def _with_unit(count: int, words: str, singular: str, plural: str) -> str:
	unit = plural if count >= 2 else singular
	# "un million de dirhams", "deux milliards de dirhams", but "un million deux cents dirhams".
	if words.endswith(("million", "millions", "milliard", "milliards")):
		return f"{words} de {unit}"
	return f"{words} {unit}"


def montant_en_lettres(amount, currency: str | None = "MAD") -> str:
	"""The amount in French words with its currency, without sign: for 12345.67 MAD,
	"douze mille trois cent quarante-cinq dirhams et soixante-sept centimes"."""
	singular, plural, fraction_singular, fraction_plural, units = currency_words(currency)
	value = abs(Decimal(str(amount or 0)))
	digits = len(str(units)) - 1 if units > 1 else 0
	value = value.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
	main = int(value)
	cents = int((value - main) * units) if units > 1 else 0

	words = number_in_words(main)
	if currency in FEMININE:
		# "un" ending the number agrees with the currency: une, vingt et une, quatre-vingt-une.
		words = re.sub(r"(^|[ -])un$", r"\1une", words)
	main_words = _with_unit(main, words, singular, plural)
	if not cents:
		return main_words
	if not fraction_singular:
		# A currency whose fraction has no name: never drop the cents.
		return f"{main_words} et {cents:0{digits}d}/{units}"
	cents_words = _with_unit(cents, number_in_words(cents), fraction_singular, fraction_plural)
	if not main:
		return cents_words
	return f"{main_words} et {cents_words}"


def set_in_words(doc) -> None:
	"""Write the amounts in words in French, for the same amounts as ERPNext's
	set_total_in_words: the rounded total, unless rounding is off."""
	rounded = not doc.is_rounded_total_disabled()
	if doc.meta.get_field("in_words"):
		amount = doc.grand_total if not rounded else doc.rounded_total
		doc.in_words = montant_en_lettres(amount, doc.currency)[:240]
	if doc.meta.get_field("base_in_words"):
		amount = doc.base_grand_total if not rounded else doc.base_rounded_total
		doc.base_in_words = montant_en_lettres(amount, doc.company_currency)[:240]


class FrenchAmountInWords:
	"""extend_doctype_class mixin for the documents that print an amount in words.

	ERPNext calls set_total_in_words on validate, and also outside it: Update Items on a submitted
	order, packed items. Overriding the method covers every path."""

	def set_total_in_words(self):
		set_in_words(self)
