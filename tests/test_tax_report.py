import csv
import io
import runpy
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def tax_summary(fixture, *options, year=2025):
    calculator = runpy.run_path(str(ROOT / 'tw-pnl.py'))
    with TemporaryDirectory() as directory:
        summary = Path(directory) / 'summary.csv'
        source = ROOT / 'tests' / 'data' / fixture
        with redirect_stdout(io.StringIO()):
            calculator['main']([f'--tax-output={year}', f'--summary={summary}', *options, str(source)])
        with summary.open(encoding='utf8', newline='') as stream:
            return {row['']: float(row[str(year)]) for row in csv.DictReader(stream)}


class TaxReportTests(unittest.TestCase):
    def test_crypto_sale_spans_expired_lot_and_first_anniversary(self):
        stats = tax_summary('crypto_holding_period.csv')
        exempt = round(150 / 1.0299 - 100 / 1.0956, 2)
        taxable = round(150 / 1.0299 - 121 / 1.0919, 2)
        self.assertEqual(stats['Krypto-GuV steuerfrei'], exempt)
        self.assertEqual(stats['Krypto-Gewinne'], taxable)
        self.assertEqual(stats['Anlage SO'], taxable)

    def test_long_held_crypto_and_cash(self):
        cash_fx = round(100 / 1.0299 - 100 / 1.0956, 2)
        for options in ([], ['--usd-interest-bearing']):
            with self.subTest(options=options):
                stats = tax_summary('long_term_crypto_and_cash.csv', *options)
                self.assertEqual(stats['Krypto-Gewinne'], 0)
                self.assertEqual(stats['Krypto-Verluste'], 0)
                self.assertEqual(stats['Anlage SO'], 0)
                self.assertEqual(stats['Z19 Ausländische Kapitalerträge'], cash_fx if options else 0)

    def test_margin_repayment_and_positive_cash_are_separate(self):
        debt_fx = round(110 / 1.0321 - 110 / 1.0299, 2)
        cash_fx = round(100 / 1.0426 - 100 / 1.0299, 2)
        credit = round(2 / 1.0426, 2)
        for options in ([], ['--usd-interest-bearing']):
            with self.subTest(options=options):
                stats = tax_summary('margin_fx.csv', *options)
                self.assertEqual(stats['Zinsausgaben'], round(-10 / 1.0321, 2))
                self.assertEqual(stats['Währungsgewinne USD (steuerfrei)'], debt_fx)
                self.assertEqual(stats['Währungsgewinne USD'], cash_fx)
                self.assertEqual(stats['Anlage SO'], 0 if options else cash_fx)
                self.assertAlmostEqual(stats['Z19 Ausländische Kapitalerträge'],
                                       credit + (cash_fx if options else 0))

    def test_prior_year_symbol_change_carries_lot_to_new_symbol(self):
        stats = tax_summary('symbol_change.csv', '--assume-individual-stock')
        gain = round(1200 / 1.0299 - 1000 / 1.0956, 2)
        self.assertEqual(stats['Aktiengewinne (Z20)'], gain)
        self.assertEqual(stats['Aktienverluste (Z23)'], 0)

    def test_symbol_change_with_mismatched_legs_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Unsupported symbol change'):
            tax_summary('symbol_change_mismatch.csv', '--assume-individual-stock')

    def test_symbol_change_in_report_year(self):
        stats = tax_summary('symbol_change.csv', '--assume-individual-stock', year=2024)
        self.assertEqual(stats['Aktiengewinne (Z20)'], 0)
        self.assertEqual(stats['Einzahlungen'], round(1000 / 1.0956, 2))

    def test_short_option_carried_across_symbol_change(self):
        premium = round(797.72 / 1.0956, 2)
        stats = tax_summary('symbol_change_short_option.csv', year=2024)
        self.assertEqual(stats['Stillhalter-Gewinne'], premium)
        self.assertEqual(stats['Stillhalter-Gewinne (FIFO)'], 0)

        stats = tax_summary('symbol_change_short_option.csv')
        self.assertEqual(stats['Stillhalter-Verluste'], round(-200.28 / 1.0299, 2))
        self.assertEqual(stats['Stillhalter-Gewinne Calls (FIFO)'],
                         round(797.72 / 1.0956 - 200.28 / 1.0299, 2))
        self.assertEqual(stats['Stillhalter-Verluste (FIFO)'], 0)

    def test_options_assignment_and_dividends(self):
        stats = tax_summary('options_and_dividends.csv', '--assume-individual-stock')
        self.assertAlmostEqual(stats['Stillhalter-Gewinne'],
                               round(198.86 / 1.0465, 2) + round(98.86 / 1.0557, 2) +
                               round(148.86 / 1.0788, 2), places=2)
        self.assertEqual(stats['Stillhalter-Verluste'], round(-50.14 / 1.0694, 2))
        # The assigned put is closed at zero: its whole premium is FIFO Stillhalter gain,
        # while the delivered shares keep the strike as cost (BMF 14.05.2025, Rz. 33).
        self.assertAlmostEqual(stats['Stillhalter-Gewinne Puts (FIFO)'],
                               round(198.86 / 1.0465 - 50.14 / 1.0694, 2) +
                               round(148.86 / 1.0788, 2), places=2)
        self.assertEqual(stats['Stillhalter-Verluste (FIFO)'], 0)
        # Nothing stays open, so the account value is the cash balance.
        self.assertEqual(stats['Net Liquidating Value'], stats['Cash Balance USD'])
        self.assertEqual(stats['Stillhalter-Gewinne Calls (FIFO)'], round(98.86 / 1.0557, 2))
        self.assertEqual(stats['Long-Optionen-Gewinne'],
                         round(399.86 / 1.1360 - 301.14 / 1.1325, 2))
        self.assertEqual(stats['Aktiengewinne (Z20)'], round(9499.90 / 1.1343 - 9005 / 1.1057, 2))
        self.assertEqual(stats['Dividenden'], round(10 / 1.1419, 2))
        self.assertEqual(stats['Quellensteuer (Z41)'], round(-1.50 / 1.1419, 2))
