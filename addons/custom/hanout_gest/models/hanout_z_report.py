# -*- coding: utf-8 -*-
"""Clôture de caisse guidée (Z-Report) pour hanout."""
import base64
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_round


class PosSession(models.Model):
    """Enrichissement de la session pour le Z-Report."""

    _inherit = 'pos.session'

    # --- Coupures monnaie marocaine (billets + pièces) ---
    # Stockées sur la session pour le Z-Report
    z_count_200 = fields.Integer(string="× 200 DH", default=0)
    z_count_100 = fields.Integer(string="× 100 DH", default=0)
    z_count_50 = fields.Integer(string="× 50 DH", default=0)
    z_count_20 = fields.Integer(string="× 20 DH", default=0)
    z_count_10 = fields.Integer(string="× 10 DH", default=0)
    z_count_5 = fields.Integer(string="× 5 DH", default=0)
    z_count_2 = fields.Integer(string="× 2 DH", default=0)
    z_count_1 = fields.Integer(string="× 1 DH", default=0)
    z_count_050 = fields.Integer(string="× 0.50 DH", default=0)
    z_count_020 = fields.Integer(string="× 0.20 DH", default=0)
    z_count_010 = fields.Integer(string="× 0.10 DH", default=0)
    z_count_005 = fields.Integer(string="× 0.05 DH", default=0)
    z_count_001 = fields.Integer(string="× 0.01 DH", default=0)

    z_counted_total = fields.Monetary(
        string="Total compté",
        compute='_compute_z_counted_total',
        currency_field='currency_id',
        help="Somme des coupures saisies par le caissier.",
    )
    z_difference = fields.Monetary(
        string="Écart",
        compute='_compute_z_difference',
        currency_field='currency_id',
        help="Différence entre théorique (moins dépenses) et compté.",
    )
    z_validated = fields.Boolean(string="Z-Report validé", default=False, copy=False)
    z_validated_by = fields.Many2one('res.users', string="Validé par", copy=False, readonly=True)
    z_validated_at = fields.Datetime(string="Validé le", copy=False, readonly=True)
    z_note = fields.Text(string="Note de clôture")
    z_report_pdf = fields.Binary(string="Z-Report PDF", attachment=True, copy=False)
    z_report_filename = fields.Char(string="Nom du fichier Z-Report", copy=False)
    z_report_status = fields.Char(
        string="Z-Report",
        compute='_compute_z_report_status',
        help="État lisible du Z-Report affiché sur la fiche de session.",
    )

    @api.depends('z_validated')
    def _compute_z_report_status(self):
        for session in self:
            session.z_report_status = _("Validé") if session.z_validated else _("À faire")

    DENOMS = [
        ('200', 200.0), ('100', 100.0), ('50', 50.0), ('20', 20.0),
        ('10', 10.0), ('5', 5.0), ('2', 2.0), ('1', 1.0),
        ('050', 0.50), ('020', 0.20), ('010', 0.10), ('005', 0.05), ('001', 0.01),
    ]

    @api.depends(
        'z_count_200', 'z_count_100', 'z_count_50', 'z_count_20',
        'z_count_10', 'z_count_5', 'z_count_2', 'z_count_1',
        'z_count_050', 'z_count_020', 'z_count_010', 'z_count_005', 'z_count_001',
    )
    def _compute_z_counted_total(self):
        for session in self:
            total = 0.0
            for field, value in self.DENOMS:
                count = getattr(session, f'z_count_{field}')
                total += count * value
            session.z_counted_total = total

    @api.depends('z_counted_total', 'order_ids.payment_ids.amount', 'hanout_expense_total')
    def _compute_z_difference(self):
        for session in self:
            cash_methods = session.payment_method_ids.filtered('is_cash_count')
            cash_payments = session.order_ids.payment_ids.filtered(
                lambda p: p.payment_method_id in cash_methods
            )
            theoretical = (
                sum(cash_payments.mapped('amount'))
                - (session.hanout_expense_total or 0.0)
            )
            session.z_difference = session.z_counted_total - theoretical

    def action_hanout_open_z_report(self):
        """Ouvrir l'assistant de clôture Z-Report."""
        self.ensure_one()
        if self.state not in ('closing_control', 'closed'):
            raise UserError(_("La session doit être en cours de clôture ou fermée."))
        if self.z_validated:
            raise UserError(_("Le Z-Report a déjà été validé pour cette session."))
        wizard = self.env['hanout.z_report'].create({'session_id': self.id})
        return {
            'name': _("Clôture Z-Report — %s", self.config_id.name),
            'type': 'ir.actions.act_window',
            'res_model': 'hanout.z_report',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _hanout_get_denomination_fields(self):
        """Retourne la liste des champs coupures pour les templates."""
        return [f'z_count_{field}' for field, _ in self.DENOMS]


class HanoutZReport(models.TransientModel):
    """Assistant étape par étape pour la clôture de caisse (Z-Report).

    Étapes :
    1. Vérification session (théorique, dépenses, paiements)
    2. Comptage espèces par coupure
    3. Récapitulatif + écart
    4. Validation + signature gérant
    """

    _name = 'hanout.z_report'
    _description = "Clôture Z-Report hanout"

    session_id = fields.Many2one(
        comodel_name='pos.session',
        string="Session",
        required=True,
        ondelete='cascade',
        readonly=True,
    )
    config_id = fields.Many2one(related='session_id.config_id', string="Caisse", readonly=True)
    shop_id = fields.Many2one(related='session_id.hanout_shop_id', string="Magasin", readonly=True)
    company_id = fields.Many2one(related='session_id.company_id', string="Société", readonly=True)
    currency_id = fields.Many2one(related='session_id.currency_id', string="Devise", readonly=True)

    # --- Étape 1 : Infos session ---
    state = fields.Selection(
        selection=[
            ('step1', "1. Vérification"),
            ('step2', "2. Comptage espèces"),
            ('step3', "3. Récapitulatif"),
            ('step4', "4. Validation"),
            ('done', "Terminé"),
        ],
        string="Étape",
        default='step1',
        required=True,
    )

    # --- Données théoriques (read-only) ---
    theoretical_cash = fields.Monetary(
        string="Théorique espèces (Odoo)",
        currency_field='currency_id',
        compute='_compute_theoretical',
    )
    hanout_expenses = fields.Monetary(
        string="Dépenses hanout du jour",
        currency_field='currency_id',
        compute='_compute_theoretical',
    )
    adjusted_theoretical = fields.Monetary(
        string="Théorique ajusté (moins dépenses)",
        currency_field='currency_id',
        compute='_compute_theoretical',
    )
    non_cash_payments = fields.Monetary(
        string="Paiements non-espèces (carte, chèque, crédit)",
        currency_field='currency_id',
        compute='_compute_theoretical',
    )

    @api.depends('session_id')
    def _compute_theoretical(self):
        for wiz in self:
            session = wiz.session_id
            payments = session.order_ids.payment_ids
            cash_methods = session.payment_method_ids.filtered('is_cash_count')
            cash_payments = payments.filtered(
                lambda p: p.payment_method_id in cash_methods
            )
            non_cash_payments = payments - cash_payments

            wiz.theoretical_cash = sum(cash_payments.mapped('amount'))
            wiz.hanout_expenses = session.hanout_expense_total or 0.0
            wiz.adjusted_theoretical = wiz.theoretical_cash - wiz.hanout_expenses
            wiz.non_cash_payments = sum(non_cash_payments.mapped('amount'))

    # --- Étape 2 : Comptage par coupure ---
    z_count_200 = fields.Integer(string="× 200 DH", default=0)
    z_count_100 = fields.Integer(string="× 100 DH", default=0)
    z_count_50 = fields.Integer(string="× 50 DH", default=0)
    z_count_20 = fields.Integer(string="× 20 DH", default=0)
    z_count_10 = fields.Integer(string="× 10 DH", default=0)
    z_count_5 = fields.Integer(string="× 5 DH", default=0)
    z_count_2 = fields.Integer(string="× 2 DH", default=0)
    z_count_1 = fields.Integer(string="× 1 DH", default=0)
    z_count_050 = fields.Integer(string="× 0.50 DH", default=0)
    z_count_020 = fields.Integer(string="× 0.20 DH", default=0)
    z_count_010 = fields.Integer(string="× 0.10 DH", default=0)
    z_count_005 = fields.Integer(string="× 0.05 DH", default=0)
    z_count_001 = fields.Integer(string="× 0.01 DH", default=0)

    counted_total = fields.Monetary(
        string="Total compté",
        currency_field='currency_id',
        compute='_compute_counted_total',
    )

    DENOMS = PosSession.DENOMS

    @api.depends(
        'z_count_200', 'z_count_100', 'z_count_50', 'z_count_20',
        'z_count_10', 'z_count_5', 'z_count_2', 'z_count_1',
        'z_count_050', 'z_count_020', 'z_count_010', 'z_count_005', 'z_count_001',
    )
    def _compute_counted_total(self):
        for wiz in self:
            total = 0.0
            for field, value in self.DENOMS:
                count = getattr(wiz, f'z_count_{field}')
                total += count * value
            wiz.counted_total = total

    # --- Étape 3 : Récapitulatif ---
    difference = fields.Monetary(
        string="Écart (Compté - Théorique ajusté)",
        currency_field='currency_id',
        compute='_compute_difference',
    )
    difference_abs = fields.Monetary(
        string="Écart absolu",
        currency_field='currency_id',
        compute='_compute_difference',
    )
    is_over = fields.Boolean(compute='_compute_difference', help="Compté > Théorique (surplus)")
    is_under = fields.Boolean(compute='_compute_difference', help="Compté < Théorique (manquant)")

    @api.depends('counted_total', 'adjusted_theoretical')
    def _compute_difference(self):
        for wiz in self:
            diff = wiz.counted_total - wiz.adjusted_theoretical
            wiz.difference = diff
            wiz.difference_abs = abs(diff)
            wiz.is_over = diff > 0
            wiz.is_under = diff < 0

    # --- Étape 4 : Validation ---
    validated_by = fields.Many2one(
        comodel_name='res.users',
        string="Validé par (gérant)",
        default=lambda self: self.env.user,
        required=True,
    )
    validation_note = fields.Text(string="Commentaire sur l'écart")
    z_report_pdf = fields.Binary(string="Z-Report PDF", readonly=True, attachment=True)
    z_report_filename = fields.Char(string="Nom fichier PDF")

    # --- Actions navigation ---
    def action_next(self):
        self.ensure_one()
        steps = ['step1', 'step2', 'step3', 'step4', 'done']
        idx = steps.index(self.state)
        if idx < len(steps) - 1:
            self.state = steps[idx + 1]
        return self._reopen()

    def action_previous(self):
        self.ensure_one()
        steps = ['step1', 'step2', 'step3', 'step4', 'done']
        idx = steps.index(self.state)
        if idx > 0:
            self.state = steps[idx - 1]
        return self._reopen()

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # --- Validation finale ---
    def action_validate(self):
        self.ensure_one()
        if self.state != 'step4':
            raise UserError(_("Veuillez compléter toutes les étapes avant de valider."))

        # Vérifier droit gérant
        if not self.env.user.has_group('hanout_gest.group_hanout_gerant'):
            raise UserError(_("Seul un gérant Hanout peut valider le Z-Report."))

        # Reporter les comptages sur la session
        for field, _value in self.DENOMS:
            setattr(self.session_id, f'z_count_{field}', getattr(self, f'z_count_{field}'))

        # Le validateur réel est l'utilisateur qui exécute l'action, pas
        # l'utilisateur qui a créé l'assistant.
        validator = self.env.user
        self.validated_by = validator
        self.session_id.write({
            'z_validated': True,
            'z_validated_by': validator.id,
            'z_validated_at': fields.Datetime.now(),
            'z_note': self.validation_note,
        })

        # Générer le PDF
        pdf = self._generate_pdf()
        self.session_id.write({
            'z_report_pdf': pdf,
            'z_report_filename': f"ZReport_{self.session_id.name}_{fields.Date.today()}.pdf",
        })
        self.z_report_pdf = pdf
        self.z_report_filename = f"ZReport_{self.session_id.name}_{fields.Date.today()}.pdf"

        self.state = 'done'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Z-Report validé"),
                'message': _(
                    "Session %(session)s clôturée. Écart : %(diff)s.",
                    session=self.session_id.name,
                    diff=self.currency_id.format(self.difference),
                ),
                'type': 'success' if self.difference == 0 else 'warning',
                'sticky': True,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_download_pdf(self):
        self.ensure_one()
        if not self.z_report_pdf:
            raise UserError(_("Aucun PDF généré. Validez d'abord le Z-Report."))
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/hanout.z_report/{self.id}/z_report_pdf/{self.z_report_filename}?download=true',
            'target': 'self',
        }

    def _generate_pdf(self):
        """Générer le PDF du Z-Report via QWeb."""
        self.ensure_one()
        report = self.env.ref('hanout_gest.action_report_hanout_z_report')
        pdf, _ = report._render_qweb_pdf(report, self.ids)
        return base64.b64encode(pdf)

    @api.model
    def default_get(self, fields_list):
        """Pré-remplir les coupures depuis la session si déjà saisies."""
        res = super().default_get(fields_list)
        if res.get('session_id'):
            session = self.env['pos.session'].browse(res['session_id'])
            for field, _value in self.DENOMS:
                session_val = getattr(session, f'z_count_{field}', 0)
                if session_val:
                    res[f'z_count_{field}'] = session_val
        return res