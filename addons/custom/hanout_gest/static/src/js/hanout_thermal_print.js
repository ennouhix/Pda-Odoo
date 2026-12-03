/** Impression ticket thermique 58mm pour hanout.
 *
 * Composants :
 * - hanout_gest.ThermalReceipt : template OWL pour le ticket
 * - ThermalPrintService : service pour imprimer via POS Printer (IoT/Network)
 * - Bouton test dans la configuration de caisse
 */

import { Component, onMounted, useState, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { formatMonetary } from "@web/views/fields/formatters";
import { formatDateTime } from "@web/core/l10n/dates";

// Service d'impression thermique (utilise l'imprimante POS configurée)
export class ThermalPrintService {
    constructor(env) {
        this.env = env;
        this.orm = env.services.orm;
        this.notification = env.services.notification;
        this.pos = env.services.pos; // service POS si disponible
    }

    /** Imprimer un ticket pour une commande */
    async printOrderReceipt(order, config) {
        try {
            // Récupérer le HTML du ticket via le template
            const html = await this._renderReceipt(order, config);

            // Si imprimante POS (IoT/Network) configurée
            if (config.iface_print_via_proxy && config.proxy_id) {
                return await this._printViaProxy(html, config);
            }

            // Sinon fallback : impression navigateur (window.print)
            return this._printViaBrowser(html);
        } catch (err) {
            this.notification.add(`Erreur impression: ${err.message}`, { type: "danger" });
            throw err;
        }
    }

    /** Imprimer un ticket de test */
    async printTestReceipt(config) {
        const mockOrder = this._createMockOrder(config);
        return this.printOrderReceipt(mockOrder, config);
    }

    /** Rendre le template OWL en HTML string */
    async _renderReceipt(order, config) {
        const renderer = this.env.services.renderer;
        return renderer.render("hanout_gest.ThermalReceipt", {
            order: this._prepareOrderData(order),
            config: this._prepareConfigData(config),
            widget: {
                format_monetary: (val, cur) => formatMonetary(val || 0, { currency: cur?.symbol || 'MAD' }),
                format_float: (val, uom) => val.toFixed(uom?.rounding === 0.01 ? 2 : 0),
                format_datetime: (dt) => formatDateTime(dt, { format: 'short' }),
            },
            env: { user: this.env.user },
        });
    }

    /** Imprimer via proxy IoT/Network (POS Printer) */
    async _printViaProxy(html, config) {
        // Utiliser l'API POS Printer d'Odoo (hw_proxy)
        const proxy = config.proxy_id;
        if (!proxy) throw new Error("Aucun proxy IoT configuré");

        // Envoyer le HTML à l'imprimante via le proxy
        // Note: l'implémentation exacte dépend du driver (ESC/POS, etc.)
        // Ici on utilise l'action standard Odoo pos.print.receipt
        return this.orm.call("pos.order", "action_print_receipt", [[order.id]], {
            printer_id: proxy.id,
        });
    }

    /** Fallback impression navigateur (nouvel onglet + window.print) */
    _printViaBrowser(html) {
        const printWindow = window.open('', '_blank', 'width=400,height=600');
        printWindow.document.write(`
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="utf-8">
                <title>Ticket</title>
                <style>
                    @media print { @page { margin: 0; size: 58mm auto; } body { margin: 0; padding: 2mm; } }
                    * { font-family: 'DejaVu Sans Mono', monospace; font-size: 11px; }
                </style>
            </head>
            <body>${html}</body>
            </html>
        `);
        printWindow.document.close();
        printWindow.focus();
        printWindow.print();
        setTimeout(() => printWindow.close(), 1000);
    }

    _prepareOrderData(order) {
        return {
            ...order,
            pos_reference: order.pos_reference || order.name,
            date_order: order.date_order,
            user_id: order.user_id,
            partner_id: order.partner_id,
            lines: order.lines?.map(l => ({
                product_id: l.product_id,
                qty: l.qty,
                price_subtotal_incl: l.price_subtotal_incl,
                discount: l.discount,
            })) || [],
            payment_ids: order.payment_ids?.map(p => ({
                payment_method_id: p.payment_method_id,
                amount: p.amount,
            })) || [],
            amount_untaxed: order.amount_untaxed,
            amount_tax: order.amount_tax,
            amount_total: order.amount_total,
            amount_paid: order.amount_paid,
            currency_id: order.currency_id,
        };
    }

    _prepareConfigData(config) {
        return {
            hanout_shop_name: config.hanout_shop_name,
            hanout_shop_address: config.hanout_shop_address,
            hanout_shop_phone: config.hanout_shop_phone,
            hanout_receipt_format: config.hanout_receipt_format,
            hanout_receipt_qr_code: config.hanout_receipt_qr_code,
            name: config.name,
        };
    }

    _createMockOrder(config) {
        const now = new Date();
        return {
            name: "TEST-001",
            pos_reference: "TEST-001",
            date_order: now,
            user_id: { id: this.env.user.id, name: this.env.user.name },
            partner_id: null,
            lines: [
                { product_id: { display_name: "Pain 500g", uom_id: { rounding: 1 } }, qty: 2, price_subtotal_incl: 14.00, discount: 0 },
                { product_id: { display_name: "Lait 1L", uom_id: { rounding: 0.01 } }, qty: 1, price_subtotal_incl: 8.50, discount: 0 },
                { product_id: { display_name: "Œufs x6", uom_id: { rounding: 1 } }, qty: 1, price_subtotal_incl: 12.00, discount: 10 },
            ],
            payment_ids: [
                { payment_method_id: { name: "Espèces" }, amount: 30.00 },
            ],
            amount_untaxed: 30.75,
            amount_tax: 3.75,
            amount_total: 34.50,
            amount_paid: 35.00,
            currency_id: { symbol: "MAD", position: "after" },
        };
    }
}

// Composant bouton test impression (pour la vue config POS)
export class ThermalPrintTestButton extends Component {
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({ loading: false });
    }

    async onTestPrint() {
        this.state.loading = true;
        try {
            // Récupérer la config depuis le contexte
            const configId = this.props.configId || this.props.context?.active_id;
            if (!configId) throw new Error("ID caisse non trouvé");

            const config = await this.orm.read("pos.config", [configId], [
                'hanout_shop_name', 'hanout_shop_address', 'hanout_shop_phone',
                'hanout_receipt_format', 'hanout_receipt_qr_code', 'name',
                'iface_print_via_proxy', 'proxy_id'
            ]);

            // Rendu HTML côté client (simplifié pour le test)
            const html = await this._renderTestReceipt(config[0]);
            this._printViaBrowser(html);

            this.notification.add("Ticket de test envoyé à l'imprimante", { type: "success" });
        } catch (err) {
            this.notification.add(`Erreur: ${err.message}`, { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    async _renderTestReceipt(config) {
        const mockOrder = {
            pos_reference: "TEST-001",
            date_order: new Date(),
            user_id: { name: "Caissier Test" },
            lines: [
                { product_id: { display_name: "Pain 500g" }, qty: 2, price_subtotal_incl: 14.00, discount: 0 },
                { product_id: { display_name: "Lait 1L" }, qty: 1, price_subtotal_incl: 8.50, discount: 0 },
            ],
            payment_ids: [
                { payment_method_id: { name: "Espèces" }, amount: 25.00 },
            ],
            amount_untaxed: 19.50,
            amount_tax: 2.50,
            amount_total: 22.00,
            amount_paid: 25.00,
            currency_id: { symbol: "MAD" },
        };

        // Template HTML inline pour le test
        const formatMoney = (v) => (v || 0).toFixed(2) + " MAD";
        const formatDate = (d) => new Date(d).toLocaleString('fr-MA');

        return `
            <div class="hanout_thermal_receipt" data-width="${config.hanout_receipt_format}">
                <div class="thermal-header text-center">
                    <div class="thermal-zellige"></div>
                    <div class="thermal-shop-name">${config.hanout_shop_name || config.name}</div>
                    ${config.hanout_shop_address ? `<div class="thermal-shop-line">${config.hanout_shop_address}</div>` : ''}
                    ${config.hanout_shop_phone ? `<div class="thermal-shop-line">☎ ${config.hanout_shop_phone}</div>` : ''}
                    <div class="thermal-zellige thermal-zellige-thin"></div>
                </div>
                <div class="thermal-info">
                    <div class="thermal-row"><span class="thermal-label">Ticket:</span><span class="thermal-value">TEST-001</span></div>
                    <div class="thermal-row"><span class="thermal-label">Date:</span><span class="thermal-value">${formatDate(mockOrder.date_order)}</span></div>
                    <div class="thermal-row"><span class="thermal-label">Caissier:</span><span class="thermal-value">${mockOrder.user_id.name}</span></div>
                </div>
                <hr class="thermal-divider"/>
                <div class="thermal-lines">
                    ${mockOrder.lines.map(l => `
                        <div class="thermal-line">
                            <div class="thermal-line-main">
                                <span class="thermal-line-name">${l.product_id.display_name}</span>
                                ${l.qty !== 1 ? `<span class="thermal-line-qty">× ${l.qty}</span>` : ''}
                            </div>
                            <div class="thermal-line-price text-end"><span class="thermal-line-total">${formatMoney(l.price_subtotal_incl)}</span></div>
                        </div>
                    `).join('')}
                </div>
                <hr class="thermal-divider"/>
                <div class="thermal-totals">
                    <div class="thermal-row"><span class="thermal-label">Total HT</span><span class="thermal-value">${formatMoney(mockOrder.amount_untaxed)}</span></div>
                    <div class="thermal-row"><span class="thermal-label">TVA</span><span class="thermal-value">${formatMoney(mockOrder.amount_tax)}</span></div>
                    <div class="thermal-row thermal-total"><span class="thermal-label">TOTAL TTC</span><span class="thermal-value">${formatMoney(mockOrder.amount_total)}</span></div>
                </div>
                <hr class="thermal-divider"/>
                <div class="thermal-payments">
                    <div class="thermal-payments-title">MODES DE PAIEMENT</div>
                    ${mockOrder.payment_ids.map(p => `
                        <div class="thermal-row"><span class="thermal-label">${p.payment_method_id.name}</span><span class="thermal-value">${formatMoney(p.amount)}</span></div>
                    `).join('')}
                    <div class="thermal-row thermal-change"><span class="thermal-label">Rendu monnaie</span><span class="thermal-value">${formatMoney(mockOrder.amount_paid - mockOrder.amount_total)}</span></div>
                </div>
                <hr class="thermal-divider"/>
                <div class="thermal-thanks text-center">
                    <div class="thermal-zellige thermal-zellige-thin"></div>
                    <div class="thermal-thanks-ar">شكرا لزيارتكم</div>
                    <div class="thermal-thanks-fr">Merci de votre visite !</div>
                    <div class="thermal-thanks-sub">À bientôt, inchallah</div>
                    <div class="thermal-zellige thermal-zellige-thin"></div>
                </div>
            </div>
        `;
    }

    _printViaBrowser(html) {
        const printWindow = window.open('', '_blank', 'width=400,height=600');
        printWindow.document.write(`
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="utf-8">
                <style>
                    @media print { @page { margin: 0; size: 58mm auto; } body { margin: 0; padding: 2mm; } }
                    * { font-family: 'DejaVu Sans Mono', monospace; font-size: 11px; }
                    .thermal-zellige { height: 16px; margin: 4px 0; background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='1.5'%3E%3Cpath d='M12 2L15.09 8.26L22 9.27L17 14.14L18.18 21L12 17.77L5.82 21L7 14.14L2 9.27L8.91 8.26L12 2Z'/%3E%3C/svg%3E") repeat-x center; background-size: 16px 16px; }
                    .thermal-zellige-thin { height: 8px; background-size: 8px 8px; opacity: 0.8; }
                    .thermal-header { margin-bottom: 6px; }
                    .thermal-shop-name { font-size: 16px; font-weight: 900; letter-spacing: 2px; text-transform: uppercase; }
                    .thermal-shop-line { font-size: 9px; }
                    .thermal-row { display: flex; justify-content: space-between; margin: 1px 0; }
                    .thermal-label { font-weight: 600; }
                    .thermal-value { font-weight: 400; text-align: right; min-width: 40%; }
                    .thermal-divider { border: none; border-top: 1px dashed #000; margin: 4px 0; }
                    .thermal-line-main { display: flex; justify-content: space-between; }
                    .thermal-line-price { font-weight: 600; white-space: nowrap; }
                    .thermal-total { font-size: 14px; font-weight: 900; margin-top: 4px; padding-top: 4px; border-top: 2px solid #000; }
                    .thermal-total .thermal-value { font-size: 16px; }
                    .thermal-payments-title { text-align: center; font-size: 10px; font-weight: 700; letter-spacing: 1px; margin-bottom: 4px; }
                    .thermal-change { color: #dc3545; font-weight: 700; }
                    .thermal-thanks-ar { font-size: 16px; font-weight: 700; direction: rtl; }
                    .thermal-thanks-fr { font-size: 12px; font-weight: 700; }
                    .thermal-thanks-sub { font-size: 9px; font-style: italic; }
                </style>
            </head>
            <body>${html}</body>
            </html>
        `);
        printWindow.document.close();
        printWindow.focus();
        printWindow.print();
        setTimeout(() => printWindow.close(), 1000);
    }
}

ThermalPrintTestButton.template = "hanout_gest.ThermalPrintTestButton";
ThermalPrintTestButton.props = {
    configId: { type: [Number, String], optional: true },
    context: { type: Object, optional: true },
};

// Template du bouton : static/src/xml/hanout_thermal_print.xml (bundle backend).
// Ne jamais manipuler le DOM ici : les modules s'exécutent dans le <head>,
// avant que document.body n'existe.

// Enregistrer le service. La valeur enregistrée doit exposer un `start(env)
// (objet littéral), sinon `Object.assign(Object.create(service), {name})`
// d'Odoo heurte la propriété `name` non modifiable d'une classe et casse
// tout le client web.
registry.category("services").add("hanout_thermal_print", {
    start(env) {
        return new ThermalPrintService(env);
    },
});
registry.category("components").add("ThermalPrintTestButton", ThermalPrintTestButton);