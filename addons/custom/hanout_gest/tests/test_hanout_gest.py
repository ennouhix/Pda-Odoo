# -*- coding: utf-8 -*-
"""Tests du module hanout_gest (magasin, dépenses et clôture de caisse)."""
from psycopg2 import IntegrityError

from datetime import timedelta
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase
from odoo import fields


def _mark_session_closed(session):
    """Placer la session dans l'état « fermée » pour les besoins du test.

    La clôture comptable native d'Odoo exige un plan comptable complet et
    un équilibrage des écritures ; la base de test ne les fournit pas.
    Le dashboard et le Z-Report ne s'intéressent qu'à l'état final de la
    session et à ses paiements : on force donc cet état.
    """
    session.write({
        'state': 'closed',
        'stop_at': fields.Datetime.now(),
    })


class HanoutTestDataMixin:
    """Données partagées : un magasin, sa caisse et une session ouverte."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # La création d'une caisse POS exige un journal bancaire, que la base
        # de test ne possède pas tant qu'aucun plan comptable n'est installé.
        if not cls.env['account.journal'].search([
            ('type', '=', 'bank'),
            ('company_id', '=', cls.env.company.id),
        ], limit=1):
            cls.env['account.journal'].create({
                'name': 'Banque test',
                'type': 'bank',
                'code': 'BNKT',
            })
        cls.shop = cls.env['hanout.shop'].create({
            'name': 'Hanout Test',
            'code': 'HT',
        })
        cls.config = cls.env['pos.config'].create({
            'name': 'Caisse Test',
            'hanout_shop_id': cls.shop.id,
        })
        cls.session = cls.env['pos.session'].create({
            'config_id': cls.config.id,
            'user_id': cls.env.uid,
        })


class TestHanoutShop(HanoutTestDataMixin, TransactionCase):
    """Tests du modèle ``hanout.shop``."""

    def test_shop_links_config_and_session(self):
        """La caisse et sa session sont rattachées au magasin hanout."""
        self.assertEqual(self.config.hanout_shop_id, self.shop)
        self.assertIn(self.config, self.shop.pos_config_ids)
        self.assertEqual(self.session.hanout_shop_id, self.shop)

    def test_shop_identity_available_on_ticket(self):
        """Le ticket de caisse reprend l'identité du magasin hanout."""
        self.shop.write({
            'phone': '06 12 34 56 78',
            'address': '12 rue du marché',
        })

        self.assertEqual(self.config.hanout_shop_name, self.shop.name)
        self.assertEqual(self.config.hanout_shop_phone, '06 12 34 56 78')
        self.assertEqual(self.config.hanout_shop_address, '12 rue du marché')

    def test_simple_mode_applies_cash_fast_payment(self):
        """Le mode simplifié règle la caisse et branche le paiement rapide espèces."""
        # Ces réglages ne sont modifiables que caisse fermée : on utilise une
        # seconde caisse sans session ouverte.
        config = self.env['pos.config'].create({
            'name': 'Caisse simple',
            'hanout_shop_id': self.shop.id,
        })
        cash_journal = self.env['account.journal'].create({
            'name': 'Caisse simple',
            'type': 'cash',
            'code': 'CSHT',
        })
        cash_method = self.env['pos.payment.method'].create({
            'name': 'Espèces simple',
            'journal_id': cash_journal.id,
        })
        config.write({
            'payment_method_ids': [(4, cash_method.id)],
            'hanout_simple_mode': False,
        })

        config.action_hanout_apply_simple_mode()

        self.assertTrue(config.hanout_simple_mode)
        self.assertTrue(config.use_fast_payment)
        self.assertEqual(config.fast_payment_method_ids, cash_method)
        self.assertFalse(config.manual_discount)

    def test_config_with_shop_enables_simple_mode(self):
        """Rattacher une caisse à un magasin active le mode simplifié."""
        config = self.env['pos.config'].create({
            'name': 'Caisse auto',
            'hanout_shop_id': self.shop.id,
        })

        self.assertTrue(config.hanout_simple_mode)

    def test_config_simple_mode_requires_shop(self):
        """Une caisse en mode hanout sans magasin est refusée."""
        with self.assertRaises(ValidationError):
            self.env['pos.config'].create({
                'name': 'Caisse hors magasin',
                'hanout_simple_mode': True,
            })

    def test_config_without_shop_stays_standard(self):
        """Une caisse Point de Vente classique reste possible."""
        config = self.env['pos.config'].create({
            'name': 'Caisse standard',
        })

        self.assertFalse(config.hanout_simple_mode)
        self.assertFalse(config.hanout_shop_id)

    def test_shop_code_unique_per_company(self):
        """Deux magasins ne peuvent pas partager le même code."""
        with self.assertRaises(IntegrityError):
            self.env['hanout.shop'].create({
                'name': 'Autre hanout',
                'code': 'HT',
            })


class TestHanoutOpenPos(HanoutTestDataMixin, TransactionCase):
    """Démarrage de la caisse depuis le module hanout."""

    def test_open_pos_without_config_raises(self):
        """Un magasin sans caisse explique quoi faire au lieu de planter."""
        shop = self.env['hanout.shop'].create({
            'name': 'Hanout sans caisse',
            'code': 'HSC',
        })

        with self.assertRaises(UserError):
            shop.action_hanout_open_pos()

    def test_open_pos_opens_the_only_config(self):
        """Avec une seule caisse, le bouton ouvre directement l'interface POS."""
        self.shop.pos_config_ids = [(6, 0, self.config.ids)]

        action = self.shop.action_hanout_open_pos()

        self.assertEqual(action['type'], 'ir.actions.act_url')
        self.assertIn('/pos/ui/%d' % self.config.id, action['url'])

    def test_open_pos_lets_choose_between_configs(self):
        """Avec plusieurs caisses, le bouton propose le choix du magasin."""
        second = self.env['pos.config'].create({
            'name': 'Caisse secondaire',
            'hanout_shop_id': self.shop.id,
        })

        action = self.shop.action_hanout_open_pos()

        self.assertEqual(action['type'], 'ir.actions.act_window')
        self.assertEqual(action['res_model'], 'pos.config')
        self.assertIn(second.id, action['domain'][0][2])


class TestHanoutTicketSequence(HanoutTestDataMixin, TransactionCase):
    """Numérotation des tickets par magasin."""

    def test_shop_gets_ticket_sequence(self):
        """Créer un magasin crée sa séquence de ticket préfixée par son code."""
        self.assertTrue(self.shop.sequence_id)
        self.assertEqual(self.shop.sequence_id.prefix, 'HT/%(range_year)s/')
        self.assertEqual(self.shop.sequence_id.padding, 6)

    def test_config_uses_shop_sequence(self):
        """La caisse imprime ses tickets avec la séquence du magasin."""
        self.assertEqual(self.config.order_seq_id, self.shop.sequence_id)

    def test_two_configs_share_shop_sequence(self):
        """Deux caisses du même magasin partagent la numérotation."""
        second = self.env['pos.config'].create({
            'name': 'Caisse deuxième',
            'hanout_shop_id': self.shop.id,
        })

        self.assertEqual(second.order_seq_id, self.shop.sequence_id)
        self.assertEqual(second.order_seq_id, self.config.order_seq_id)

    def test_ticket_name_uses_shop_sequence(self):
        """Le ticket est nommé HCS/2026/000007 : magasin, année, numéro."""
        order = self.env['pos.order'].create({
            'session_id': self.session.id,
            'amount_tax': 0.0,
            'amount_total': 0.0,
            'amount_paid': 0.0,
            'amount_return': 0.0,
        })
        order.pos_reference = '260-1-000007'

        name = order._get_order_name_from_pos_reference()

        self.assertTrue(name.startswith('HT/'))
        self.assertTrue(name.endswith('/000007'))
        self.assertNotIn(' - ', name)

    def test_shop_code_change_updates_sequence_prefix(self):
        """Renommer le code du magasin met à jour le préfixe des tickets."""
        self.shop.code = 'HTC'

        self.assertEqual(self.shop.sequence_id.prefix, 'HTC/%(range_year)s/')


class TestHanoutCompanyRules(HanoutTestDataMixin, TransactionCase):
    """Cloisonnement des données hanout par société."""

    def test_shop_and_expense_are_society_scoped(self):
        """Un utilisateur ne voit pas les magasins ni dépenses de l'autre société."""
        company_b = self.env['res.company'].create({'name': 'Hanout B'})
        shop_b = self.env['hanout.shop'].with_company(company_b).create({
            'name': 'Hanout B',
            'code': 'HB',
            'company_id': company_b.id,
        })
        expense_b = self.env['hanout.expense'].with_company(company_b).create({
            'name': 'Dépense B',
            'amount': 10.0,
            'shop_id': shop_b.id,
            'company_id': company_b.id,
        })
        user = self.env['res.users'].create({
            'name': 'Gérant société A',
            'login': 'gerant.societe.a@hanout.test',
            'company_id': self.shop.company_id.id,
            'company_ids': [(6, 0, self.shop.company_id.ids)],
            'group_ids': [(6, 0, [
                self.env.ref('hanout_gest.group_hanout_gerant').id,
            ])],
        })

        shops = self.env['hanout.shop'].with_user(user).search([])
        expenses = self.env['hanout.expense'].with_user(user).search([])

        self.assertIn(self.shop, shops)
        self.assertNotIn(shop_b, shops)
        self.assertNotIn(expense_b, expenses)


class TestHanoutExpense(HanoutTestDataMixin, TransactionCase):
    """Tests du modèle ``hanout.expense``."""

    def _create_expense(self, **values):
        """Créer une dépense minimale sur la session de test."""
        defaults = {
            'name': 'Livraison boissons',
            'amount': 15.0,
            'shop_id': self.shop.id,
            'session_id': self.session.id,
        }
        defaults.update(values)
        return self.env['hanout.expense'].create(defaults)

    def test_expense_defaults_to_single_shop(self):
        """Une société à un seul magasin pré-remplit la dépense."""
        company = self.env['res.company'].create({'name': 'Hanout mono-magasin'})
        shop = self.env['hanout.shop'].with_company(company).create({
            'name': 'Hanout unique',
            'code': 'HU',
            'company_id': company.id,
        })

        expense = self.env['hanout.expense'].with_company(company).create({
            'name': 'Café',
            'amount': 3.0,
        })

        self.assertEqual(expense.shop_id, shop)

    def test_expense_shop_must_belong_to_company(self):
        """Le magasin d'une dépense doit appartenir à sa société."""
        company_b = self.env['res.company'].create({'name': 'Hanout C'})
        shop_b = self.env['hanout.shop'].with_company(company_b).create({
            'name': 'Hanout C',
            'code': 'HC',
            'company_id': company_b.id,
        })

        with self.assertRaises(ValidationError):
            self._create_expense(shop_id=shop_b.id)

    def test_expense_amount_must_be_positive(self):
        """Un montant nul ou négatif est refusé."""
        with self.assertRaises(ValidationError):
            self._create_expense(amount=0)
        with self.assertRaises(ValidationError):
            self._create_expense(amount=-5)

    def test_expense_requires_label(self):
        """Le libellé de la dépense est obligatoire."""
        with self.assertRaises(IntegrityError):
            self._create_expense(name=False)

    def test_expense_total_on_session(self):
        """Le total des dépenses de la session est la somme des montants."""
        self._create_expense(amount=15.0)
        self._create_expense(name='Transport', amount=5.0)

        self.assertEqual(self.session.hanout_expense_total, 20.0)
        self.assertEqual(len(self.session.hanout_expense_ids), 2)

    def test_expense_rejected_on_closed_session(self):
        """Une dépense ne peut pas être ajoutée après clôture."""
        self.session.state = 'closed'
        with self.assertRaises(ValidationError):
            self._create_expense()

    def test_cash_balance_deducts_expenses(self):
        """Le théorique de caisse est diminué des dépenses hanout."""
        self.assertTrue(self.session.cash_control)
        self.session.cash_register_balance_start = 100.0
        self._create_expense(amount=20.0)

        self.assertEqual(self.session.cash_register_balance_end, 80.0)


class TestHanoutCredit(HanoutTestDataMixin, TransactionCase):
    """Carnet de crédit client : plafond, solde et règlements."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Les moyens de paiement d'une caisse ne sont modifiables que caisse
        # fermée : on prépare une caisse dédiée au carnet, sans session.
        cls.credit_config = cls.env['pos.config'].create({
            'name': 'Caisse carnet',
            'hanout_shop_id': cls.shop.id,
        })
        cls.credit_method = cls.credit_config._hanout_ensure_credit_method()
        cls.credit_config.write({
            'payment_method_ids': [(4, cls.credit_method.id)],
        })
        cls.credit_session = cls.env['pos.session'].create({
            'config_id': cls.credit_config.id,
            'user_id': cls.env.uid,
        })
        cls.partner = cls.env['res.partner'].create({
            'name': 'Client Carnet',
            'hanout_credit_limit': 100.0,
        })

    def _create_credit_order(self, amount, partner=None):
        """Créer un ticket payé avec le moyen de paiement « Crédit carnet »."""
        partner_id = self.partner.id if partner is None else (partner.id if partner else False)
        order = self.env['pos.order'].create({
            'session_id': self.credit_session.id,
            'partner_id': partner_id,
            'amount_tax': 0.0,
            'amount_total': amount,
            'amount_paid': amount,
            'amount_return': 0.0,
        })
        self.env['pos.payment'].create({
            'pos_order_id': order.id,
            'amount': amount,
            'payment_method_id': self.credit_method.id,
        })
        return order

    def _create_invoice(self, amount):
        """Créer une créance comptable ouverte au nom du client."""
        receivable = self.env['account.account'].search([
            ('account_type', '=', 'asset_receivable'),
        ], limit=1)
        if not receivable:
            self.skipTest("Plan comptable absent de la base de test")
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.partner.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Vente à crédit',
                'quantity': 1.0,
                'price_unit': amount,
            })],
        })
        move.action_post()
        return move

    def test_credit_method_is_customer_account(self):
        """Le moyen de paiement carnet est un compte client sans journal."""
        self.assertEqual(self.credit_method.type, 'pay_later')
        self.assertFalse(self.credit_method.journal_id)
        self.assertTrue(self.credit_method.split_transactions)

    def test_credit_sale_within_limit(self):
        """Une vente à crédit dans le plafond est acceptée."""
        self._create_credit_order(40.0)
        self.partner.invalidate_recordset()

        self.assertEqual(self.partner.hanout_credit_pending, 40.0)
        self.assertEqual(self.partner.hanout_credit_available, 60.0)

    def test_credit_sale_above_limit_refused(self):
        """Une vente à crédit qui dépasse le plafond est refusée."""
        self._create_credit_order(80.0)

        with self.assertRaises(UserError):
            self._create_credit_order(30.0)

    def test_credit_sale_without_partner_refused(self):
        """Le carnet exige un client nommé."""
        with self.assertRaises(UserError):
            self._create_credit_order(10.0, partner=False)

    def test_credit_without_limit_is_allowed(self):
        """Sans plafond renseigné, le carnet est illimité."""
        self.partner.hanout_credit_limit = 0.0

        self._create_credit_order(500.0)
        self.partner.invalidate_recordset()

        self.assertEqual(self.partner.hanout_credit_pending, 500.0)
        self.assertEqual(self.partner.hanout_credit_available, 0.0)

    def test_credit_payment_partially_reconciles_debt(self):
        """Un règlement partiel réduit la dette du client."""
        self._create_invoice(40.0)
        journal = self.env['account.journal'].search([
            ('type', '=', 'bank'),
            ('company_id', '=', self.env.company.id),
        ], limit=1)
        wizard = self.env['hanout.credit.payment'].create({
            'partner_id': self.partner.id,
            'amount': 25.0,
            'journal_id': journal.id,
        })

        wizard.action_register()
        self.partner.invalidate_recordset()

        self.assertAlmostEqual(self.partner.hanout_credit_balance, 15.0, places=2)

    def test_credit_payment_above_balance_refused(self):
        """Un règlement supérieur au solde est refusé."""
        self._create_invoice(40.0)
        journal = self.env['account.journal'].search([
            ('type', '=', 'bank'),
            ('company_id', '=', self.env.company.id),
        ], limit=1)
        wizard = self.env['hanout.credit.payment'].create({
            'partner_id': self.partner.id,
            'amount': 50.0,
            'journal_id': journal.id,
        })

        with self.assertRaises(UserError):
            wizard.action_register()

    def test_debtor_search_lists_indebted_partner(self):
        """L'écran des débiteurs retrouve les clients qui doivent de l'argent."""
        self._create_invoice(40.0)

        debtors = self.env['res.partner'].search([
            ('hanout_credit_balance', '>', 0),
        ])

        self.assertIn(self.partner, debtors)


class TestHanoutStock(HanoutTestDataMixin, TransactionCase):
    """Tests des alertes de rupture et du stock au scan."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({
            'name': 'Thé vert',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'HTHT0001',
            'available_in_pos': True,
            'lst_price': 5.0,
        })
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1,
        )
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.shop_location = cls.env['stock.location'].create({
            'name': 'Réserve Hanout Test',
            'usage': 'internal',
            'location_id': cls.warehouse.view_location_id.id,
        })
        cls.shop.stock_location_id = cls.shop_location

    def _set_stock(self, location, quantity):
        """Fixer le stock d'un emplacement (sans passer par le scan)."""
        quant = self.env['stock.quant'].search([
            ('product_id', '=', self.product.id),
            ('location_id', '=', location.id),
        ], limit=1)
        if quant:
            quant.with_context(inventory_mode=True).inventory_quantity = quantity
            quant.with_context(inventory_mode=True).action_apply_inventory()
        else:
            quant = self.env['stock.quant'].with_context(
                inventory_mode=True,
            ).create({
                'product_id': self.product.id,
                'location_id': location.id,
                'inventory_quantity': quantity,
            })
            quant.action_apply_inventory()
        self.product.invalidate_recordset()

    def test_low_stock_flag_follows_threshold(self):
        """L'alerte suit le stock disponible et le minimum de réappro."""
        self._set_stock(self.shop_location, 0.0)
        self.assertTrue(self.product.hanout_low_stock)

        self._set_stock(self.shop_location, 10.0)
        self.assertFalse(self.product.hanout_low_stock)

        self.env['stock.warehouse.orderpoint'].create({
            'name': 'Seuil thé vert',
            'product_id': self.product.id,
            'location_id': self.shop_location.id,
            'product_min_qty': 5.0,
            'product_max_qty': 20.0,
        })
        self.product.invalidate_recordset()
        self.assertEqual(self.product.hanout_reordering_min_qty, 5.0)
        self.assertFalse(self.product.hanout_low_stock)

        self._set_stock(self.shop_location, 4.0)
        self.assertTrue(self.product.hanout_low_stock)

    def test_low_stock_search_domain(self):
        """Le filtre de rupture retrouve les articles épuisés."""
        self._set_stock(self.shop_location, 0.0)

        self.assertIn(
            self.product,
            self.env['product.product'].search([('hanout_low_stock', '=', True)]),
        )

        self._set_stock(self.shop_location, 12.0)
        self.assertNotIn(
            self.product,
            self.env['product.product'].search([('hanout_low_stock', '=', True)]),
        )
        self.assertIn(
            self.product,
            self.env['product.product'].search([('hanout_low_stock', '!=', True)]),
        )

    def test_low_stock_readable_without_stock_group(self):
        """Un caissier sans droit stock peut lire l'alerte (seuil en sudo)."""
        user = self.env['res.users'].create({
            'name': 'Caissier sans stock',
            'login': 'caissier.sans.stock@hanout.test',
            'group_ids': [(6, 0, [
                self.env.ref('base.group_user').id,
                self.env.ref('point_of_sale.group_pos_user').id,
            ])],
        })
        self._set_stock(self.shop_location, 0.0)

        product = self.product.with_user(user)

        self.assertTrue(product.hanout_low_stock)
        self.assertEqual(product.hanout_reordering_min_qty, 0.0)

    def test_service_products_never_flagged(self):
        """Un article de service n'a pas d'alerte de rupture."""
        service = self.env['product.product'].create({
            'name': 'Livraison',
            'type': 'service',
        })

        self.assertFalse(service.hanout_low_stock)

    def test_consumable_products_never_flagged(self):
        """Un consommable n'a pas de stock : aucune alerte de rupture."""
        consumable = self.env['product.product'].create({
            'name': 'Serviette en papier',
            'type': 'consu',
            'is_storable': False,
            'available_in_pos': True,
        })

        self.assertFalse(consumable.hanout_low_stock)
        self.assertNotIn(
            consumable,
            self.env['product.product'].search([('hanout_low_stock', '=', True)]),
        )

    def test_pos_loads_stock_fields(self):
        """La caisse reçoit le seuil de réappro pour afficher l'alerte."""
        fields_list = self.env['product.product']._load_pos_data_fields(
            self.config,
        )

        self.assertIn('hanout_reordering_min_qty', fields_list)

    def test_pos_data_uses_shop_stock(self):
        """Le stock exposé à la caisse est celui du magasin, pas de l'entrepôt."""
        self._set_stock(self.stock_location, 30.0)
        self._set_stock(self.shop_location, 4.0)

        variant_data = self.env['product.product']._load_pos_data_read(
            self.product, self.config,
        )
        template_data = self.env['product.template']._load_pos_data_read(
            self.product.product_tmpl_id, self.config,
        )

        self.assertEqual(variant_data[0]['hanout_shop_qty'], 4.0)
        self.assertEqual(template_data[0]['hanout_shop_qty'], 4.0)

    def test_pos_refresh_follows_shop_operations(self):
        """La caisse relit le stock réel après une vente ou une réappro."""
        self._set_stock(self.shop_location, 5.0)

        quantities = self.config.hanout_shop_quantities(self.product.ids)
        self.assertEqual(quantities['products'][self.product.id], 5.0)
        self.assertEqual(
            quantities['templates'][self.product.product_tmpl_id.id], 5.0,
        )

        # Sortie de stock du magasin, comme une vente encaissée en caisse.
        self.env['stock.quant']._update_available_quantity(
            self.product, self.shop_location, -3.0,
        )

        quantities = self.config.hanout_shop_quantities(self.product.ids)
        self.assertEqual(quantities['products'][self.product.id], 2.0)
        self.assertEqual(
            quantities['templates'][self.product.product_tmpl_id.id], 2.0,
        )

    def test_barcode_onchange_fills_product(self):
        """Le scan du code-barres renseigne l'article."""
        operation = self.env['hanout.stock.operation'].new({
            'shop_id': self.shop.id,
            'barcode': 'HTHT0001',
        })

        result = operation._onchange_barcode()

        self.assertIsNone(result)
        self.assertEqual(operation.product_id, self.product)

    def test_unknown_barcode_warns(self):
        """Un code-barres inconnu prévient le caissier sans planter."""
        operation = self.env['hanout.stock.operation'].new({
            'shop_id': self.shop.id,
            'barcode': 'INCONNU-000',
        })

        result = operation._onchange_barcode()

        self.assertEqual(result['warning']['title'], "Code-barres inconnu")
        self.assertFalse(operation.product_id)

    def test_create_from_barcode_only(self):
        """Un enregistrement saisi au seul code-barres trouve l'article."""
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'barcode': 'HTHT0001',
        })

        self.assertEqual(operation.product_id, self.product)

    def test_create_with_unknown_barcode_raises(self):
        """Un code-barres inconnu donne un message clair, pas un champ vide."""
        with self.assertRaises(UserError):
            self.env['hanout.stock.operation'].create({
                'shop_id': self.shop.id,
                'barcode': 'INCONNU-999',
            })

    def test_consumable_barcode_warns(self):
        """Un consommable scanné est refusé avec un message clair."""
        self.env['product.product'].create({
            'name': 'Serviette en papier',
            'type': 'consu',
            'is_storable': False,
            'barcode': 'HSERV0001',
        })
        operation = self.env['hanout.stock.operation'].new({
            'shop_id': self.shop.id,
            'barcode': 'HSERV0001',
        })

        result = operation._onchange_barcode()

        self.assertEqual(result['warning']['title'], "Article non stockable")
        self.assertFalse(operation.product_id)

    def test_consumable_cannot_be_inventoried(self):
        """Un consommable n'a pas de quant : la validation est refusée."""
        consumable = self.env['product.product'].create({
            'name': 'Serviette en papier',
            'type': 'consu',
            'is_storable': False,
        })
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'operation': 'inventory',
            'product_id': consumable.id,
            'quantity': 3.0,
            'shop_location_id': self.shop_location.id,
        })

        with self.assertRaises(UserError):
            operation.action_apply()

        self.assertEqual(operation.state, 'draft')

    def test_restock_moves_stock_to_shop(self):
        """La réappro valide un transfert entrepôt → magasin."""
        self._set_stock(self.stock_location, 20.0)
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'operation': 'restock',
            'product_id': self.product.id,
            'quantity': 7.0,
            'source_location_id': self.stock_location.id,
            'shop_location_id': self.shop_location.id,
        })

        operation.action_apply()

        self.assertEqual(operation.state, 'done')
        self.assertTrue(operation.date)
        self.assertEqual(operation.picking_id.state, 'done')
        self.assertEqual(operation.picking_id.location_dest_id, self.shop_location)
        self.assertEqual(
            self.product.with_context(location=self.shop_location.id).qty_available,
            7.0,
        )

    def test_restock_refused_without_stock(self):
        """Impossible de réapprovisionner depuis un entrepôt vide."""
        self._set_stock(self.stock_location, 0.0)
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'operation': 'restock',
            'product_id': self.product.id,
            'quantity': 3.0,
            'source_location_id': self.stock_location.id,
            'shop_location_id': self.shop_location.id,
        })

        with self.assertRaises(UserError):
            operation.action_apply()

        self.assertEqual(operation.state, 'draft')

    def test_restock_requires_distinct_locations(self):
        """La source et l'emplacement du magasin doivent différer."""
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'operation': 'restock',
            'product_id': self.product.id,
            'quantity': 2.0,
            'source_location_id': self.shop_location.id,
            'shop_location_id': self.shop_location.id,
        })

        with self.assertRaises(UserError):
            operation.action_apply()

    def test_inventory_sets_shop_quantity(self):
        """L'inventaire aligne le stock du magasin sur le comptage."""
        self._set_stock(self.shop_location, 2.0)
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'operation': 'inventory',
            'product_id': self.product.id,
            'quantity': 9.0,
            'shop_location_id': self.shop_location.id,
        })

        operation.action_apply()

        self.assertEqual(operation.state, 'done')
        self.assertEqual(
            self.product.with_context(location=self.shop_location.id).qty_available,
            9.0,
        )

    def test_operation_cannot_be_applied_twice(self):
        """Une opération validée ne peut pas être rejouée."""
        operation = self.env['hanout.stock.operation'].create({
            'shop_id': self.shop.id,
            'operation': 'inventory',
            'product_id': self.product.id,
            'quantity': 1.0,
            'shop_location_id': self.shop_location.id,
        })
        operation.action_apply()

        with self.assertRaises(UserError):
            operation.action_apply()


class TestHanoutPurchase(HanoutTestDataMixin, TransactionCase):
    """Achats fournisseurs et réception guidée d'un magasin."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1,
        )
        cls.shop.warehouse_id = cls.warehouse
        cls.shop_location = cls.env['stock.location'].create({
            'name': 'Réserve achat Hanout Test',
            'usage': 'internal',
            'location_id': cls.warehouse.view_location_id.id,
        })
        cls.shop.stock_location_id = cls.shop_location
        cls.vendor = cls.env['res.partner'].create({
            'name': 'Grossiste Test',
            'supplier_rank': 1,
        })
        cls.product = cls.env['product.product'].create({
            'name': 'Huile test',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'HPUR0001',
            'purchase_ok': True,
            'list_price': 10.0,
            'standard_price': 6.0,
        })

    def _create_order(self, shop=True, quantity=10.0, product=None):
        """Créer une demande d'achat fournisseur."""
        product = product or self.product
        return self.env['purchase.order'].create({
            'partner_id': self.vendor.id,
            'hanout_shop_id': self.shop.id if shop else False,
            'order_line': [(0, 0, {
                'product_id': product.id,
                'product_qty': quantity,
                'price_unit': 6.0,
            })],
        })

    def _receipt_wizard(self, order, quantities):
        """Ouvrir l'assistant de réception d'une commande confirmée."""
        picking = order.picking_ids
        wizard = self.env['hanout.receipt'].with_context(
            default_picking_id=picking.id,
        ).create({})
        self.assertEqual(len(wizard.line_ids), len(quantities))
        for line, quantity in zip(wizard.line_ids, quantities):
            line.quantity = quantity
        return wizard, picking

    def test_confirmed_order_receives_into_shop(self):
        """La réception d'une commande hanout arrive dans le magasin."""
        order = self._create_order()

        order.button_confirm()

        picking = order.picking_ids
        self.assertEqual(order.state, 'purchase')
        self.assertEqual(picking.location_dest_id, self.shop_location)
        self.assertEqual(picking.hanout_shop_id, self.shop)
        self.assertEqual(order.hanout_pending_picking_id, picking)

    def test_guided_receipt_puts_stock_in_shop(self):
        """La réception guidée range la marchandise en boutique."""
        order = self._create_order()
        order.button_confirm()
        wizard, picking = self._receipt_wizard(order, [10.0])

        result = wizard.action_validate()

        picking.invalidate_recordset()
        order.invalidate_recordset()
        self.assertEqual(picking.state, 'done')
        self.assertFalse(order.hanout_pending_picking_id)
        self.assertEqual(result['tag'], 'display_notification')
        self.assertEqual(
            result['params']['next']['res_model'],
            'stock.picking',
            "Après validation, l'écran revient à la liste des réceptions.",
        )
        self.assertEqual(
            self.product.with_context(
                location=self.shop_location.id,
            ).qty_available,
            10.0,
        )

    def test_partial_receipt_creates_backorder(self):
        """Une livraison partielle laisse un reliquat à recevoir."""
        order = self._create_order()
        order.button_confirm()
        wizard, picking = self._receipt_wizard(order, [4.0])

        wizard.action_validate()

        picking.invalidate_recordset()
        backorder = picking.backorder_ids
        self.assertEqual(picking.state, 'done')
        self.assertEqual(len(backorder), 1)
        self.assertEqual(backorder.hanout_shop_id, self.shop)
        self.assertEqual(backorder.location_dest_id, self.shop_location)
        self.assertEqual(
            self.product.with_context(
                location=self.shop_location.id,
            ).qty_available,
            4.0,
        )

    def test_scan_increments_received_quantity(self):
        """Chaque scan augmente de 1 la quantité reçue de l'article."""
        order = self._create_order()
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [0.0])

        wizard.barcode = 'HPUR0001'
        result = wizard._onchange_barcode()

        self.assertIsNone(result)
        self.assertEqual(wizard.line_ids.quantity, 1.0)
        self.assertFalse(wizard.barcode)

    def test_manual_entry_adds_quantity(self):
        """La saisie manuelle ajoute la quantité à l'article choisi."""
        order = self._create_order()
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [0.0])

        wizard.write({
            'manual_product_id': self.product.id,
            'manual_quantity': 3.0,
        })
        action = wizard.action_add_manual_quantity()

        self.assertEqual(action['res_model'], 'hanout.receipt')
        self.assertEqual(action['res_id'], wizard.id)
        self.assertEqual(wizard.line_ids.quantity, 3.0)
        self.assertFalse(wizard.manual_product_id)
        self.assertEqual(wizard.manual_quantity, 1.0)

    def test_manual_entry_refuses_product_outside_order(self):
        """La saisie manuelle refuse un article absent de la commande."""
        order = self._create_order()
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [0.0])
        other = self.env['product.product'].create({
            'name': 'Article hors commande',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'HORS0001',
        })
        wizard.write({
            'manual_product_id': other.id,
            'manual_quantity': 1.0,
        })

        with self.assertRaises(UserError):
            wizard.action_add_manual_quantity()

    def test_manual_entry_refuses_over_receipt(self):
        """La saisie manuelle ne dépasse pas la quantité commandée."""
        order = self._create_order(quantity=5.0)
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [4.0])
        wizard.write({
            'manual_product_id': self.product.id,
            'manual_quantity': 2.0,
        })

        with self.assertRaises(UserError):
            wizard.action_add_manual_quantity()
        self.assertEqual(wizard.line_ids.quantity, 4.0)

    def test_scan_of_article_outside_order_warns(self):
        """Un article absent de la commande est signalé au scan."""
        order = self._create_order()
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [10.0])

        wizard.barcode = 'INCONNU-000'
        result = wizard._onchange_barcode()

        self.assertEqual(result['warning']['title'], "Article hors commande")
        self.assertFalse(wizard.barcode)

    def test_over_receipt_is_refused(self):
        """On ne peut pas recevoir plus que la quantité commandée."""
        order = self._create_order()
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [12.0])

        with self.assertRaises(UserError):
            wizard.action_validate()

    def test_tracked_product_uses_standard_receipt(self):
        """Un article suivi par lot n'est pas réceptionné en mode guidé."""
        tracked = self.env['product.product'].create({
            'name': 'Article numéroté',
            'type': 'consu',
            'is_storable': True,
            'tracking': 'lot',
        })
        order = self._create_order(product=tracked)
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [5.0])

        with self.assertRaises(UserError):
            wizard.action_validate()

    def test_standard_purchase_keeps_warehouse_destination(self):
        """Une commande sans magasin reste dans le circuit standard."""
        order = self._create_order(shop=False)

        order.button_confirm()

        picking = order.picking_ids
        self.assertFalse(picking.hanout_shop_id)
        self.assertEqual(picking.location_dest_id, self.warehouse.lot_stock_id)
        with self.assertRaises(UserError):
            picking.action_hanout_guided_receipt()

    def test_purchase_order_opens_guided_receipt(self):
        """Le bouton de la commande ouvre la réception en attente."""
        order = self._create_order()
        order.button_confirm()

        action = order.action_hanout_guided_receipt()

        self.assertEqual(action['res_model'], 'hanout.receipt')
        receipt = self.env['hanout.receipt'].browse(action['res_id'])
        self.assertEqual(receipt.picking_id, order.picking_ids)
        self.assertEqual(
            receipt.line_ids.move_id, order.picking_ids.move_ids,
        )

    def test_receive_all_fills_wizard_and_reopens_it(self):
        """« Tout recevoir » remplit les lignes et rouvre l'écran à jour."""
        order = self._create_order(quantity=8.0)
        order.button_confirm()
        wizard, _picking = self._receipt_wizard(order, [3.0])

        action = wizard.action_receive_all()

        self.assertEqual(action['res_model'], 'hanout.receipt')
        self.assertEqual(action['res_id'], wizard.id)
        self.assertEqual(wizard.line_ids.quantity, 8.0)
        self.assertEqual(
            wizard.line_ids.move_id, order.picking_ids.move_ids,
        )


class TestHanoutDashboard(HanoutTestDataMixin, TransactionCase):
    """Tests du modèle ``hanout.dashboard`` (KPIs et graphiques)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Produits pour les ventes
        cls.product1 = cls.env['product.product'].create({
            'name': 'Eau 1.5L',
            'is_storable': True,
            'barcode': 'EAU001',
            'lst_price': 5.0,
            'standard_price': 3.0,
            'available_in_pos': True,
        })
        cls.product2 = cls.env['product.product'].create({
            'name': 'Pain',
            'is_storable': True,
            'barcode': 'PAIN001',
            'lst_price': 2.0,
            'standard_price': 1.2,
            'available_in_pos': True,
        })
        # Journal de caisse
        cls.cash_journal = cls.env['account.journal'].create({
            'name': 'Caisse Test',
            'type': 'cash',
            'code': 'CSHT',
        })
        cls.cash_method = cls.env['pos.payment.method'].create({
            'name': 'Espèces',
            'journal_id': cls.cash_journal.id,
        })
        # Les moyens de paiement d'une caisse ne sont modifiables que caisse
        # fermée : on utilise une caisse dédiée, sans session ouverte.
        cls.config = cls.env['pos.config'].create({
            'name': 'Caisse dashboard',
            'hanout_shop_id': cls.shop.id,
        })
        cls.config.write({'payment_method_ids': [(6, 0, [cls.cash_method.id])]})

    def _create_session_and_orders(self, days_ago=0, orders_data=None):
        """Créer une session fermée avec des tickets."""
        date = fields.Date.context_today(self) - timedelta(days=days_ago)
        session = self.env['pos.session'].create({
            'config_id': self.config.id,
            'user_id': self.env.uid,
            'start_at': fields.Datetime.to_string(fields.Datetime.now() - timedelta(days=days_ago, hours=2)),
        })
        session.action_pos_session_open()
        for order_data in (orders_data or []):
            order = self.env['pos.order'].create({
                'session_id': session.id,
                'partner_id': order_data.get('partner_id'),
                'amount_tax': 0.0,
                'amount_total': order_data['amount'],
                'amount_paid': order_data['amount'],
                'amount_return': 0.0,
                'state': 'paid',
                'date_order': fields.Datetime.to_string(fields.Datetime.now() - timedelta(days=days_ago, hours=1)),
            })
            self.env['pos.payment'].create({
                'pos_order_id': order.id,
                'amount': order_data['amount'],
                'payment_method_id': self.cash_method.id,
            })
            for line_data in order_data.get('lines', []):
                subtotal = line_data['product'].lst_price * line_data['qty']
                self.env['pos.order.line'].create({
                    'order_id': order.id,
                    'product_id': line_data['product'].id,
                    'qty': line_data['qty'],
                    'price_unit': line_data['product'].lst_price,
                    'price_subtotal': subtotal,
                    'price_subtotal_incl': subtotal,
                    'discount': 0.0,
                })
        _mark_session_closed(session)
        return session

    def test_get_kpis_empty_period(self):
        """KPIs à zéro quand aucune session sur la période."""
        today = fields.Date.context_today(self)
        kpis = self.env['hanout.dashboard'].get_kpis(self.shop.id, today, today)
        self.assertEqual(kpis['kpis']['ca'], 0.0)
        self.assertEqual(kpis['kpis']['tickets'], 0)
        self.assertEqual(kpis['kpis']['avg_basket'], 0.0)

    def test_get_kpis_with_sales(self):
        """KPIs corrects avec des ventes."""
        today = fields.Date.context_today(self)
        self._create_session_and_orders(orders_data=[
            {'amount': 20.0, 'lines': [{'product': self.product1, 'qty': 2}, {'product': self.product2, 'qty': 5}]},
            {'amount': 15.0, 'lines': [{'product': self.product1, 'qty': 3}]},
        ])
        kpis = self.env['hanout.dashboard'].get_kpis(self.shop.id, today, today)
        self.assertEqual(kpis['kpis']['ca'], 35.0)
        self.assertEqual(kpis['kpis']['tickets'], 2)
        self.assertAlmostEqual(kpis['kpis']['avg_basket'], 17.5, places=1)
        # Marge : (5-3)*2 + (2-1.2)*5 + (5-3)*3 = 4 + 4 + 6 = 14
        self.assertAlmostEqual(kpis['kpis']['margin'], 14.0, places=1)
        self.assertAlmostEqual(kpis['kpis']['margin_rate'], 40.0, places=1)

    def test_get_kpis_with_expenses(self):
        """KPIs incluent les dépenses."""
        today = fields.Date.context_today(self)
        self.env['hanout.expense'].create([
            {'name': 'Transport', 'amount': 30.0, 'shop_id': self.shop.id, 'date': today, 'category': 'transport'},
            {'name': 'Électricité', 'amount': 50.0, 'shop_id': self.shop.id, 'date': today, 'category': 'utilities'},
        ])
        kpis = self.env['hanout.dashboard'].get_kpis(self.shop.id, today, today)
        self.assertEqual(kpis['kpis']['expenses'], 80.0)
        self.assertEqual(kpis['kpis']['expense_by_category']['transport'], 30.0)
        self.assertEqual(kpis['kpis']['expense_by_category']['utilities'], 50.0)

    def test_get_sales_chart(self):
        """Graphique CA sur 7 jours."""
        today = fields.Date.context_today(self)
        # Vente hier
        self._create_session_and_orders(days_ago=1, orders_data=[{'amount': 100.0, 'lines': []}])
        chart = self.env['hanout.dashboard'].get_sales_chart(self.shop.id, days=7)
        self.assertEqual(len(chart['labels']), 7)
        self.assertEqual(len(chart['data']), 7)
        # Hier devrait avoir 100
        yesterday_idx = -2  # avant-dernier = hier
        self.assertEqual(chart['data'][yesterday_idx], 100.0)

    def test_get_top_products(self):
        """Top produits triés par CA."""
        today = fields.Date.context_today(self)
        self._create_session_and_orders(orders_data=[
            {'amount': 50.0, 'lines': [{'product': self.product1, 'qty': 10}]},  # CA 50
            {'amount': 20.0, 'lines': [{'product': self.product2, 'qty': 10}]},  # CA 20
        ])
        top = self.env['hanout.dashboard'].get_top_products(self.shop.id, limit=5, days=30)
        self.assertEqual(len(top), 2)
        self.assertEqual(top[0]['name'], 'Eau 1.5L')
        self.assertEqual(top[0]['amount'], 50.0)
        self.assertEqual(top[1]['name'], 'Pain')
        self.assertEqual(top[1]['amount'], 20.0)

    def test_get_expenses_chart(self):
        """Graphique dépenses par catégorie."""
        today = fields.Date.context_today(self)
        self.env['hanout.expense'].create([
            {'name': 'Transport', 'amount': 30.0, 'shop_id': self.shop.id, 'date': today, 'category': 'transport'},
            {'name': 'Transport 2', 'amount': 20.0, 'shop_id': self.shop.id, 'date': today, 'category': 'transport'},
            {'name': 'Élec', 'amount': 50.0, 'shop_id': self.shop.id, 'date': today, 'category': 'utilities'},
        ])
        chart = self.env['hanout.dashboard'].get_expenses_chart(self.shop.id, days=30)
        self.assertEqual(len(chart['labels']), 2)
        self.assertIn('Transport', chart['labels'])
        self.assertIn('Électricité / eau', chart['labels'])
        transport_idx = chart['labels'].index('Transport')
        self.assertEqual(chart['data'][transport_idx], 50.0)

    def test_get_hourly_sales(self):
        """Ventes par heure."""
        today = fields.Date.context_today(self)
        session = self.env['pos.session'].create({
            'config_id': self.config.id,
            'user_id': self.env.uid,
            'start_at': fields.Datetime.now(),
        })
        session.action_pos_session_open()
        order = self.env['pos.order'].create({
            'session_id': session.id,
            'amount_tax': 0.0,
            'amount_total': 42.0,
            'amount_paid': 42.0,
            'amount_return': 0.0,
            'state': 'paid',
            'date_order': fields.Datetime.to_string(fields.Datetime.now().replace(hour=14, minute=30)),
        })
        self.env['pos.payment'].create({
            'pos_order_id': order.id,
            'amount': 42.0,
            'payment_method_id': self.cash_method.id,
        })
        _mark_session_closed(session)

        hourly = self.env['hanout.dashboard'].get_hourly_sales(self.shop.id, today)
        self.assertEqual(len(hourly['labels']), 24)
        self.assertEqual(hourly['data'][14], 42.0)

    def test_get_payment_mix(self):
        """Répartition modes de paiement."""
        today = fields.Date.context_today(self)
        self._create_session_and_orders(orders_data=[
            {'amount': 60.0, 'lines': []},
            {'amount': 40.0, 'lines': []},
        ])
        mix = self.env['hanout.dashboard'].get_payment_mix(self.shop.id, today, today)
        self.assertEqual(len(mix['labels']), 1)
        self.assertEqual(mix['labels'][0], 'Espèces')
        self.assertEqual(mix['data'][0], 100.0)


class TestHanoutZReport(HanoutTestDataMixin, TransactionCase):
    """Tests du Z-Report (clôture guidée)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cash_journal = cls.env['account.journal'].create({
            'name': 'Caisse Test',
            'type': 'cash',
            'code': 'CSHT',
        })
        cls.cash_method = cls.env['pos.payment.method'].create({
            'name': 'Espèces',
            'journal_id': cls.cash_journal.id,
            'is_cash_count': True,
        })
        cls.card_method = cls.env['pos.payment.method'].create({
            'name': 'Carte',
            'journal_id': cls.env['account.journal'].create({
                'name': 'Banque Test',
                'type': 'bank',
                'code': 'BNKT',
            }).id,
        })
        # Les moyens de paiement d'une caisse ne sont modifiables que caisse
        # fermée : on utilise une caisse dédiée, sans session ouverte.
        cls.config = cls.env['pos.config'].create({
            'name': 'Caisse Z-Report',
            'hanout_shop_id': cls.shop.id,
        })
        cls.config.write({
            'payment_method_ids': [(6, 0, [cls.cash_method.id, cls.card_method.id])],
        })
        cls.gerant_user = cls.env['res.users'].create({
            'name': 'Gérant Test',
            'login': 'gerant.test@hanout.test',
            'group_ids': [(6, 0, [cls.env.ref('hanout_gest.group_hanout_gerant').id])],
        })

    def _create_closed_session(self, cash_amount=500.0, card_amount=200.0, expenses=None):
        """Créer une session fermée avec ventes et dépenses optionnelles."""
        today = fields.Date.context_today(self)
        session = self.env['pos.session'].create({
            'config_id': self.config.id,
            'user_id': self.env.uid,
            'cash_register_balance_start': 100.0,
        })
        session.action_pos_session_open()

        # Vente espèces
        order1 = self.env['pos.order'].create({
            'session_id': session.id,
            'amount_tax': 0.0,
            'amount_total': cash_amount,
            'amount_paid': cash_amount,
            'amount_return': 0.0,
            'state': 'paid',
        })
        self.env['pos.payment'].create({
            'pos_order_id': order1.id,
            'amount': cash_amount,
            'payment_method_id': self.cash_method.id,
        })

        # Vente carte
        if card_amount:
            order2 = self.env['pos.order'].create({
                'session_id': session.id,
                'amount_tax': 0.0,
                'amount_total': card_amount,
                'amount_paid': card_amount,
                'amount_return': 0.0,
                'state': 'paid',
            })
            self.env['pos.payment'].create({
                'pos_order_id': order2.id,
                'amount': card_amount,
                'payment_method_id': self.card_method.id,
            })

        # Dépenses
        if expenses:
            for exp in expenses:
                self.env['hanout.expense'].create({
                    'name': exp['name'],
                    'amount': exp['amount'],
                    'shop_id': self.shop.id,
                    'session_id': session.id,
                    'date': today,
                    'category': exp.get('category', 'other'),
                })

        _mark_session_closed(session)
        return session

    def test_z_report_wizard_creation(self):
        """Création du wizard Z-Report sur session fermée."""
        session = self._create_closed_session(cash_amount=500.0, card_amount=200.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        self.assertEqual(wizard.state, 'step1')
        self.assertEqual(wizard.session_id, session)
        self.assertEqual(wizard.theoretical_cash, 500.0)  # espèces seulement
        self.assertEqual(wizard.non_cash_payments, 200.0)  # carte

    def test_z_report_theoretical_adjusted_with_expenses(self):
        """Théorique ajusté = espèces - dépenses."""
        session = self._create_closed_session(
            cash_amount=500.0,
            card_amount=200.0,
            expenses=[{'name': 'Transport', 'amount': 50.0, 'category': 'transport'}],
        )
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        self.assertEqual(wizard.theoretical_cash, 500.0)
        self.assertEqual(wizard.hanout_expenses, 50.0)
        self.assertEqual(wizard.adjusted_theoretical, 450.0)  # 500 - 50

    def test_z_report_denomination_counting(self):
        """Comptage par coupure calcule le total."""
        session = self._create_closed_session(cash_amount=450.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})

        # Saisir comptage : 2×200 + 1×50 = 450
        wizard.write({
            'z_count_200': 2,
            'z_count_50': 1,
        })
        self.assertEqual(wizard.counted_total, 450.0)
        self.assertEqual(wizard.difference, 0.0)
        self.assertFalse(wizard.is_over)
        self.assertFalse(wizard.is_under)

    def test_z_report_surplus_detection(self):
        """Détection surplus (compté > théorique)."""
        session = self._create_closed_session(cash_amount=450.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        wizard.write({'z_count_200': 3})  # 600 compté vs 450 théorique
        self.assertEqual(wizard.counted_total, 600.0)
        self.assertEqual(wizard.difference, 150.0)
        self.assertTrue(wizard.is_over)
        self.assertFalse(wizard.is_under)

    def test_z_report_shortage_detection(self):
        """Détection manquant (compté < théorique)."""
        session = self._create_closed_session(cash_amount=450.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        wizard.write({'z_count_100': 4})  # 400 compté vs 450 théorique
        self.assertEqual(wizard.counted_total, 400.0)
        self.assertEqual(wizard.difference, -50.0)
        self.assertTrue(wizard.is_under)
        self.assertFalse(wizard.is_over)

    def test_z_report_validation_requires_gerant(self):
        """Seul un gérant peut valider."""
        session = self._create_closed_session(cash_amount=450.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        wizard.write({'z_count_100': 4, 'z_count_50': 1})  # 450 = théorique
        wizard.state = 'step4'

        # Caissier ne peut pas valider
        with self.assertRaises(UserError):
            wizard.with_user(self.env.user).action_validate()  # utilisateur de test = caissier

        # Gérant peut valider
        wizard.with_user(self.gerant_user).action_validate()
        self.assertTrue(session.z_validated)
        self.assertEqual(session.z_validated_by, self.gerant_user)
        self.assertTrue(session.z_report_pdf)

    def test_z_report_copies_counts_to_session(self):
        """Les comptages sont copiés sur la session à la validation."""
        session = self._create_closed_session(cash_amount=450.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        wizard.write({
            'z_count_200': 2,
            'z_count_50': 1,
            'z_count_20': 0,
            'z_count_10': 0,
            'z_count_5': 0,
            'z_count_2': 0,
            'z_count_1': 0,
            'z_count_050': 0,
            'z_count_020': 0,
            'z_count_010': 0,
            'z_count_005': 0,
            'z_count_001': 0,
            'state': 'step4',
        })
        wizard.with_user(self.gerant_user).action_validate()

        self.assertEqual(session.z_count_200, 2)
        self.assertEqual(session.z_count_50, 1)
        self.assertEqual(session.z_counted_total, 450.0)
        self.assertEqual(session.z_difference, 0.0)

    def test_z_report_refused_on_open_session(self):
        """Z-Report refusé si session pas fermée."""
        session = self.env['pos.session'].create({
            'config_id': self.config.id,
            'user_id': self.env.uid,
        })
        session.action_pos_session_open()

        with self.assertRaises(UserError):
            session.action_hanout_open_z_report()

    def test_z_report_refused_if_already_validated(self):
        """Z-Report refusé si déjà validé."""
        session = self._create_closed_session(cash_amount=450.0)
        wizard = self.env['hanout.z_report'].create({'session_id': session.id})
        wizard.write({'z_count_100': 4, 'z_count_50': 1, 'state': 'step4'})
        wizard.with_user(self.gerant_user).action_validate()

        with self.assertRaises(UserError):
            session.action_hanout_open_z_report()
