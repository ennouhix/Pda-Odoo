/** Mode caisse simplifié et contrôle de stock pour un hanout.
 *
 * Le drapeau ``hanout_simple_mode`` de la caisse POS ajoute la classe
 * ``o_hanout_simple`` au document : la feuille de style du module masque
 * alors le pavé quantité/prix/remise, les actions avancées et les boutons
 * client, et agrandit les tuiles produits ainsi que le bouton d'encaissement.
 *
 * Le stock affiché et contrôlé est celui du magasin (emplacement du hanout),
 * chargé par ``product.template`` / ``product.product._load_pos_data_read`` :
 * un article épuisé en boutique ne peut pas être ajouté au panier.
 */
import { onWillDestroy } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { Chrome } from "@point_of_sale/app/pos_app";
import { ProductCard } from "@point_of_sale/app/components/product_card/product_card";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";
import { OrderSummary } from "@point_of_sale/app/screens/product_screen/order_summary/order_summary";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { RAW_SYMBOL } from "@point_of_sale/app/models/related_models/utils";

/** Délai minimal entre deux rechargements du stock (millisecondes). */
const HANOUT_REFRESH_DELAY = 5000;

/** Valeur de stock envoyée par le serveur pour un article.
 *
 * Le stock du magasin dépend de la caisse : ce n'est pas un champ Odoo, il est
 * ajouté aux données par ``_load_pos_data_read``. Les enregistrements de la
 * caisse gardent les clés non déclarées côté client dans ``record.raw``, et
 * non comme propriété de l'article.
 */
function hanoutValue(product, field) {
    return product?.raw?.[field] ?? product?.[field] ?? 0;
}

patch(Chrome.prototype, {
    setup() {
        super.setup();
        const simple = Boolean(this.pos?.config?.hanout_simple_mode);
        document.body.classList.toggle("o_hanout_simple", simple);
        // Revenir sur la caisse après une réappro ou un inventaire fait
        // dans le back-office doit afficher le stock réel, sans attendre
        // la réouverture de la session.
        const refresh = () => this.pos?._hanoutRefreshShopQty?.();
        window.addEventListener("focus", refresh);
        onWillDestroy(() => window.removeEventListener("focus", refresh));
    },
});

patch(ProductCard.prototype, {
    /** Stock du magasin de l'article affiché sur la tuile. */
    get hanoutStockQty() {
        return hanoutValue(this.props.product, "hanout_shop_qty");
    },

    /** Seuil de réapprovisionnement de l'article affiché. */
    get hanoutMinQty() {
        return hanoutValue(this.props.product, "hanout_reordering_min_qty");
    },

    /** Stock du magasin, formaté pour la tuile produit. */
    get hanoutStockLevel() {
        return this.env.utils.formatProductQty(this.hanoutStockQty, false);
    },
});

patch(ProductScreen.prototype, {
    /** Pavé numérique du mode simplifié : saisie de la quantité seulement.
     *
     * Odoo affiche le pavé dès qu'une ligne du ticket est sélectionnée ; le
     * caissier y tape la quantité puis touche « Qty ». Les modes prix et
     * remise restent des actions avancées hors de portée : leurs cases sont
     * conservées dans la grille (visibilité masquée) pour ne pas décaler les
     * autres touches.
     */
    getNumpadButtons() {
        const buttons = super.getNumpadButtons();
        if (!this.pos.config?.hanout_simple_mode) {
            return buttons;
        }
        return buttons.map((button) =>
            ["price", "discount"].includes(button.value)
                ? {
                      ...button,
                      disabled: true,
                      class: `${button.class || ""} o_hanout_numpad_hidden`,
                  }
                : button
        );
    },
});

patch(OrderSummary.prototype, {
    /** Retirer une ligne du ticket depuis la croix du mode simplifié.
     *
     * Le pavé quantité qui porte la touche de suppression native est masqué :
     * la croix de chaque ligne permet d'annuler un article au doigt, sans
     * passer par la sélection de la ligne ni par un clavier.
     */
    hanoutRemoveLine(line) {
        const order = this.currentOrder;
        if (order && line) {
            order.removeOrderline(line.combo_parent_id ?? line);
        }
    },
});

patch(PosStore.prototype, {
    async postSyncAllOrders(orders) {
        await super.postSyncAllOrders(orders);
        // Le ticket vient de sortir du stock du magasin : la tuile doit
        // afficher le nouveau niveau, et non celui du chargement.
        await this._hanoutRefreshShopQty(true);
    },

    /** Recharger le stock du magasin pour les articles déjà en caisse.
     *
     * ``force`` court-circuite l'anti-rebond : une vente doit toujours
     * rafraîchir, même si la fenêtre vient de reprendre le focus.
     */
    async _hanoutRefreshShopQty(force = false) {
        if (!this.config?.id) {
            return;
        }
        const now = Date.now();
        if (!force && now - (this.hanoutQtyRefreshAt || 0) < HANOUT_REFRESH_DELAY) {
            return;
        }
        if (this.hanoutQtyRefreshing) {
            return;
        }
        const products = this.models["product.product"].getAll();
        if (!products.length) {
            return;
        }
        this.hanoutQtyRefreshing = true;
        try {
            // Hors ligne, la caisse garde les dernières quantités connues.
            const data = await this.data.silentCall(
                "pos.config",
                "hanout_shop_quantities",
                [[this.config.id], products.map((product) => product.id)]
            );
            if (!data) {
                return;
            }
            for (const product of products) {
                const quantity = data.products?.[product.id];
                if (quantity !== undefined) {
                    product[RAW_SYMBOL].hanout_shop_qty = quantity;
                }
            }
            for (const template of this.models["product.template"].getAll()) {
                const quantity = data.templates?.[template.id];
                if (quantity !== undefined) {
                    template[RAW_SYMBOL].hanout_shop_qty = quantity;
                }
            }
            this.hanoutQtyRefreshAt = now;
        } finally {
            this.hanoutQtyRefreshing = false;
        }
    },

    /** Article concerné par une ligne en cours d'ajout. */
    _hanoutProductOfLine(vals) {
        if (vals.product_id) {
            return typeof vals.product_id === "number"
                ? this.data.models["product.product"].get(vals.product_id)
                : vals.product_id;
        }
        const template = vals.product_tmpl_id;
        if (!template) {
            return null;
        }
        return template.product_variant_ids?.[0] ?? null;
    },

    /** Quantité de cet article déjà présente dans la commande. */
    _hanoutQtyInOrder(product, order) {
        return (order?.lines ?? [])
            .filter((line) => line.product_id?.id === product.id)
            .reduce((total, line) => total + line.qty, 0);
    },

    async addLineToOrder(vals, order, opts = {}, configure = true) {
        const product = this._hanoutProductOfLine(vals);
        const isRefund = order?.preset_id?.is_return || vals.qty < 0 || opts.force;
        if (product?.is_storable && !isRefund) {
            const available =
                hanoutValue(product, "hanout_shop_qty") -
                this._hanoutQtyInOrder(product, order);
            if (available <= 0) {
                this.notification.add(
                    _t(
                        "%s : stock épuisé en boutique, la vente est bloquée.",
                        product.display_name
                    ),
                    { type: "warning" }
                );
                return;
            }
        }
        return super.addLineToOrder(vals, order, opts, configure);
    },
});
