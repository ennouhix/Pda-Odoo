# -*- coding: utf-8 -*-
"""Tableau de bord gérant hanout : KPIs et graphiques."""
from datetime import datetime, timedelta
from odoo import _, api, fields, models
from odoo.tools import float_round


class HanoutDashboard(models.Model):
    """Calculs agrégés pour le tableau de bord du gérant.

    Toutes les méthodes sont ``@api.model`` : pas d'enregistrement en base,
    juste des calculs à la volée pour l'affichage.
    """

    _name = 'hanout.dashboard'
    _description = "Tableau de bord hanout"

    # ------------------------------------------------------------------
    # KPIs principaux
    # ------------------------------------------------------------------
    @api.model
    def get_kpis(self, shop_id, date_from=None, date_to=None):
        """Retourne les indicateurs clés pour un magasin sur une période.

        :param shop_id: ID du magasin hanout
        :param date_from: date de début (inclus), défaut = aujourd'hui
        :param date_to: date de fin (inclus), défaut = aujourd'hui
        :return: dict avec CA, tickets, panier moyen, marge, dépenses, carnet, ruptures
        """
        shop = self.env['hanout.shop'].browse(shop_id).exists()
        if not shop:
            return {}

        today = fields.Date.context_today(self)
        date_from = date_from or today
        date_to = date_to or today

        # Sessions du magasin sur la période
        sessions = self.env['pos.session'].search([
            ('config_id.hanout_shop_id', '=', shop_id),
            ('start_at', '>=', date_from),
            ('stop_at', '<=', date_to + timedelta(days=1)),  # inclut la fin de journée
            ('state', 'in', ('closed', 'closing_control')),
        ])

        orders = self.env['pos.order'].search([
            ('session_id', 'in', sessions.ids),
            ('state', 'in', ('paid', 'done', 'invoiced')),
        ])

        # --- CA & Tickets ---
        total_amount = sum(orders.mapped('amount_total'))
        total_tickets = len(orders)
        avg_basket = total_amount / total_tickets if total_tickets else 0.0

        # --- Marge brute ---
        margin = 0.0
        for order in orders:
            for line in order.lines:
                margin += (line.price_unit - line.product_id.standard_price) * line.qty

        # --- Dépenses du jour ---
        expenses = self.env['hanout.expense'].search([
            ('shop_id', '=', shop_id),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
        ])
        expense_total = sum(expenses.mapped('amount'))
        expense_by_cat = dict(
            self.env['hanout.expense']._read_group(
                [('id', 'in', expenses.ids)],
                ['category'],
                ['amount:sum'],
            )
        )

        # --- Carnet crédit ---
        partners = self.env['res.partner'].search([
            ('hanout_credit_limit', '>', 0),
            ('company_id', '=', shop.company_id.id),
        ])
        credit_balance = sum(partners.mapped('hanout_credit_balance'))
        credit_pending = sum(partners.mapped('hanout_credit_pending'))
        credit_overdue = len(partners.filtered(
            lambda p: p.hanout_credit_balance > p.hanout_credit_limit * 0.9
        ))

        # --- Ruptures stock ---
        low_stock_products = self.env['product.product'].search([
            ('hanout_low_stock', '=', True),
            ('product_tmpl_id.available_in_pos', '=', True),
            ('product_tmpl_id.pos_categ_ids', '!=', False),
        ])
        # Filtrer ceux du magasin (via pos.config du magasin)
        config = self.env['pos.config'].search([
            ('hanout_shop_id', '=', shop_id),
            ('active', '=', True),
        ], limit=1)
        if config:
            quantities = self.env['product.product']._hanout_shop_quantities(
                low_stock_products, config,
            )
            low_stock_products = low_stock_products.filtered(
                lambda p: quantities.get(p.id, 0.0) <= 0
                or (p.hanout_reordering_min_qty > 0 and
                    quantities.get(p.id, 0.0) <= p.hanout_reordering_min_qty)
            )

        return {
            'shop_name': shop.name,
            'period': {'from': date_from, 'to': date_to},
            'kpis': {
                'ca': float_round(total_amount, 2),
                'tickets': total_tickets,
                'avg_basket': float_round(avg_basket, 2),
                'margin': float_round(margin, 2),
                'margin_rate': float_round(margin / total_amount * 100, 1) if total_amount else 0.0,
                'expenses': float_round(expense_total, 2),
                'expense_by_category': {k: float_round(v, 2) for k, v in expense_by_cat.items()},
                'credit_balance': float_round(credit_balance, 2),
                'credit_pending': float_round(credit_pending, 2),
                'credit_overdue_count': credit_overdue,
                'low_stock_count': len(low_stock_products),
            },
        }

    # ------------------------------------------------------------------
    # Données graphiques
    # ------------------------------------------------------------------
    @api.model
    def get_sales_chart(self, shop_id, days=7):
        """CA journalier sur N jours pour graphique barre/ligne."""
        shop = self.env['hanout.shop'].browse(shop_id).exists()
        if not shop:
            return {'labels': [], 'data': []}

        today = fields.Date.context_today(self)
        date_from = today - timedelta(days=days - 1)

        sessions = self.env['pos.session'].search([
            ('config_id.hanout_shop_id', '=', shop_id),
            ('start_at', '>=', date_from),
            ('start_at', '<=', today + timedelta(days=1)),
            ('state', 'in', ('closed', 'closing_control')),
        ])

        orders = self.env['pos.order'].search([
            ('session_id', 'in', sessions.ids),
            ('state', 'in', ('paid', 'done', 'invoiced')),
        ])

        # Grouper par jour
        daily = {}
        for order in orders:
            day = order.date_order.date()
            daily[day] = daily.get(day, 0.0) + order.amount_total

        labels = []
        data = []
        for i in range(days):
            day = date_from + timedelta(days=i)
            labels.append(day.strftime('%d/%m'))
            data.append(float_round(daily.get(day, 0.0), 2))

        return {'labels': labels, 'data': data}

    @api.model
    def get_top_products(self, shop_id, limit=10, days=30):
        """Top produits vendus (qté + CA) sur période."""
        shop = self.env['hanout.shop'].browse(shop_id).exists()
        if not shop:
            return []

        today = fields.Date.context_today(self)
        date_from = today - timedelta(days=days - 1)

        sessions = self.env['pos.session'].search([
            ('config_id.hanout_shop_id', '=', shop_id),
            ('start_at', '>=', date_from),
            ('state', 'in', ('closed', 'closing_control')),
        ])

        lines = self.env['pos.order.line'].search([
            ('order_id.session_id', 'in', sessions.ids),
            ('order_id.state', 'in', ('paid', 'done', 'invoiced')),
        ])

        # Agréger par produit
        agg = {}
        for line in lines:
            pid = line.product_id.id
            if pid not in agg:
                agg[pid] = {
                    'product': line.product_id,
                    'qty': 0.0,
                    'amount': 0.0,
                    'margin': 0.0,
                }
            agg[pid]['qty'] += line.qty
            agg[pid]['amount'] += line.price_subtotal_incl
            agg[pid]['margin'] += (line.price_unit - line.product_id.standard_price) * line.qty

        # Trier par CA décroissant
        sorted_products = sorted(
            agg.values(),
            key=lambda x: x['amount'],
            reverse=True,
        )[:limit]

        return [
            {
                'name': p['product'].display_name,
                'qty': float_round(p['qty'], 1),
                'amount': float_round(p['amount'], 2),
                'margin': float_round(p['margin'], 2),
            }
            for p in sorted_products
        ]

    @api.model
    def get_expenses_chart(self, shop_id, days=30):
        """Dépenses par catégorie sur période pour camembert."""
        shop = self.env['hanout.shop'].browse(shop_id).exists()
        if not shop:
            return {'labels': [], 'data': []}

        today = fields.Date.context_today(self)
        date_from = today - timedelta(days=days - 1)

        expenses = self.env['hanout.expense'].search([
            ('shop_id', '=', shop_id),
            ('date', '>=', date_from),
            ('date', '<=', today),
        ])

        cat_totals = dict(
            self.env['hanout.expense']._read_group(
                [('id', 'in', expenses.ids)],
                ['category'],
                ['amount:sum'],
            )
        )

        # Labels FR pour catégories
        cat_labels = dict(self.env['hanout.expense']._fields['category'].selection)

        labels = [cat_labels.get(cat, cat) for cat in cat_totals.keys()]
        data = [float_round(v, 2) for v in cat_totals.values()]

        return {'labels': labels, 'data': data}

    @api.model
    def get_hourly_sales(self, shop_id, date=None):
        """Ventes par heure pour une journée (heatmap/barres)."""
        shop = self.env['hanout.shop'].browse(shop_id).exists()
        if not shop:
            return {'labels': [], 'data': []}

        date = date or fields.Date.context_today(self)

        sessions = self.env['pos.session'].search([
            ('config_id.hanout_shop_id', '=', shop_id),
            ('start_at', '>=', date),
            ('start_at', '<', date + timedelta(days=1)),
            ('state', 'in', ('closed', 'closing_control')),
        ])

        orders = self.env['pos.order'].search([
            ('session_id', 'in', sessions.ids),
            ('state', 'in', ('paid', 'done', 'invoiced')),
        ])

        hourly = {h: 0.0 for h in range(24)}
        for order in orders:
            hour = order.date_order.hour
            hourly[hour] += order.amount_total

        labels = [f"{h:02d}h" for h in range(24)]
        data = [float_round(hourly[h], 2) for h in range(24)]

        return {'labels': labels, 'data': data}

    @api.model
    def get_payment_mix(self, shop_id, date_from=None, date_to=None):
        """Répartition des modes de paiement (espèces, carte, crédit)."""
        shop = self.env['hanout.shop'].browse(shop_id).exists()
        if not shop:
            return {'labels': [], 'data': []}

        today = fields.Date.context_today(self)
        date_from = date_from or today
        date_to = date_to or today

        sessions = self.env['pos.session'].search([
            ('config_id.hanout_shop_id', '=', shop_id),
            ('start_at', '>=', date_from),
            ('stop_at', '<=', date_to + timedelta(days=1)),
            ('state', 'in', ('closed', 'closing_control')),
        ])

        payments = self.env['pos.payment'].search([
            ('session_id', 'in', sessions.ids),
        ])

        method_totals = {}
        for payment in payments:
            method_name = payment.payment_method_id.name
            method_totals[method_name] = method_totals.get(method_name, 0.0) + payment.amount

        labels = list(method_totals.keys())
        data = [float_round(v, 2) for v in method_totals.values()]

        return {'labels': labels, 'data': data}

    # ------------------------------------------------------------------
    # Méthode agrégée pour le contrôleur / JSON-RPC
    # ------------------------------------------------------------------
    @api.model
    def dashboard_data(self, shop_id, date_from=None, date_to=None):
        """Endpoint unique pour le dashboard : retourne toutes les données d'un coup.

        :param shop_id: ID du magasin
        :param date_from: date début (string YYYY-MM-DD ou date)
        :param date_to: date fin (string YYYY-MM-DD ou date)
        :return: dict avec kpis, salesChart, topProducts, expensesChart, hourlySales, paymentMix
        """
        if isinstance(date_from, str):
            date_from = fields.Date.from_string(date_from)
        if isinstance(date_to, str):
            date_to = fields.Date.from_string(date_to)

        today = fields.Date.context_today(self)
        date_from = date_from or today - timedelta(days=6)
        date_to = date_to or today

        days_range = (date_to - date_from).days + 1

        kpis_data = self.get_kpis(shop_id, date_from, date_to)

        return {
            'kpis': kpis_data.get('kpis', {}),
            'salesChart': self.get_sales_chart(shop_id, days=days_range),
            'topProducts': self.get_top_products(shop_id, limit=10, days=30),
            'expensesChart': self.get_expenses_chart(shop_id, days=30),
            'hourlySales': self.get_hourly_sales(shop_id, date_to),
            'paymentMix': self.get_payment_mix(shop_id, date_from, date_to),
        }