/** Tableau de bord gérant hanout (OWL).
 *
 * Composant principal : hanout.Dashboard
 * - KPIs cards (CA, tickets, panier, marge, dépenses, carnet, ruptures)
 * - Graphiques Chart.js : CA 7j (barres), Top 10 produits (barres horizontales),
 *   Dépenses par catégorie (camembert), Ventes par heure (heatmap/barres),
 *   Mix paiement (donut)
 * - Filtres : magasin, période (date_from, date_to)
 * - Rafraîchissement auto 30s + bouton manuel
 */
import { Component, onWillStart, onMounted, onWillDestroy, useState, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";

const formatMAD = (value) =>
    Number(value || 0).toLocaleString("fr-MA", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " MAD";

/** Palette de couleurs hanout (cohérence avec hanout_pos.scss) */
const COLORS = {
    primary: '#2c3e50',
    success: '#27ae60',
    warning: '#f39c12',
    danger: '#e74c3c',
    info: '#3498db',
    light: '#ecf0f1',
    dark: '#2c3e50',
    chart: [
        '#2c3e50', '#3498db', '#27ae60', '#f39c12', '#e74c3c',
        '#9b59b6', '#1abc9c', '#e67e22', '#34495e', '#16a085',
    ],
};

/** Options communes Chart.js */
const COMMON_OPTIONS = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
        legend: { display: false },
        tooltip: {
            backgroundColor: '#2c3e50',
            titleFont: { size: 13 },
            bodyFont: { size: 12 },
            padding: 10,
            cornerRadius: 6,
        },
    },
    scales: {
        x: { grid: { display: false }, ticks: { font: { size: 11 } } },
        y: { grid: { color: '#f0f0f0' }, ticks: { font: { size: 11 }, callback: (v) => formatMAD(v) } },
    },
};

export class HanoutDashboard extends Component {
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = useState({
            shops: [],
            currentShop: null,
            dateFrom: null,
            dateTo: null,
            kpis: {},
            salesChart: { labels: [], data: [] },
            topProducts: [],
            expensesChart: { labels: [], data: [] },
            hourlySales: { labels: [], data: [] },
            paymentMix: { labels: [], data: [] },
            loading: false,
            lastRefresh: null,
            today: new Date().toISOString().split("T")[0],
        });
        this.chartRefs = useRef("charts");
        this.charts = {};
        this.refreshInterval = null;
        this.Chart = null;

        onWillStart(async () => await this.loadInitialData());
        onMounted(async () => {
            // Les données initiales sont chargées avant le montage : on ne
            // construit les graphiques qu'une fois le DOM disponible, puis on
            // les met à jour avec l'état courant.
            await this.initCharts();
            this.updateCharts();
            this.startAutoRefresh();
        });
        onWillDestroy(() => this.stopAutoRefresh());
    }

    /** Charger les magasins et données initiales au montage */
    async loadInitialData() {
        try {
            // Récupérer les magasins accessibles
            const shops = await this.orm.searchRead("hanout.shop", [['active', '=', true]], ['id', 'name']);
            this.state.shops = shops;

            if (shops.length === 0) {
                // Pas de magasin -> le template DashboardNoShop sera affiché via t-if dans le parent
                // Mais comme on est dans le composant principal, on gère l'état vide
                return;
            }

            // Premier magasin par défaut
            this.state.currentShop = shops[0];

            // Période par défaut : 7 derniers jours
            const today = new Date();
            const dateFrom = new Date(today);
            dateFrom.setDate(today.getDate() - 6);
            this.state.today = today.toISOString().split("T")[0];
            this.state.dateFrom = dateFrom.toISOString().split("T")[0];
            this.state.dateTo = this.state.today;

            // Charger les données
            await this.loadData(true);
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        }
    }

    /** Démarrer le rafraîchissement auto (30s) */
    startAutoRefresh() {
        this.refreshInterval = setInterval(() => this.loadData(true), 30000);
    }

    stopAutoRefresh() {
        if (this.refreshInterval) {
            clearInterval(this.refreshInterval);
            this.refreshInterval = null;
        }
    }

    /** Charger les données depuis le modèle (JSON-RPC) */
    async loadData(silent = false) {
        if (!this.state.currentShop) return;
        if (!silent) this.state.loading = true;
        try {
            // orm.call prend les arguments positionnels : (model, method, args, kwargs)
            // Notre méthode dashboard_data(shop_id, date_from, date_to)
            const data = await this.orm.call(
                "hanout.dashboard",
                "dashboard_data",
                [
                    this.state.currentShop.id,
                    this.state.dateFrom,
                    this.state.dateTo,
                ]
            );
            this.state.kpis = data.kpis || {};
            this.state.salesChart = data.salesChart || { labels: [], data: [] };
            this.state.topProducts = data.topProducts || [];
            this.state.expensesChart = data.expensesChart || { labels: [], data: [] };
            this.state.hourlySales = data.hourlySales || { labels: [], data: [] };
            this.state.paymentMix = data.paymentMix || { labels: [], data: [] };
            this.state.lastRefresh = new Date();
            this.updateCharts();
        } catch (err) {
            this.notification.add(err.message, { type: "danger" });
        } finally {
            this.state.loading = false;
        }
    }

    async ensureChartLib() {
        if (this.Chart) return this.Chart;
        if (window.Chart) {
            this.Chart = window.Chart;
            return this.Chart;
        }
        await loadBundle("web.chartjs_lib");
        this.Chart = window.Chart;
        return this.Chart;
    }

    /** Initialiser tous les graphiques Chart.js */
    async initCharts() {
        const ChartLib = await this.ensureChartLib();
        if (!ChartLib) return;
        const ctx = (id) => this.chartRefs.el?.querySelector(`#${id}`)?.getContext("2d");
        if (!ctx("salesChart")) return; // DOM pas prêt

        // 1. CA 7 jours - Barres
        this.charts.sales = new ChartLib(ctx('salesChart'), {
            type: 'bar',
            data: { labels: this.state.salesChart.labels, datasets: [{
                label: 'CA (MAD)',
                data: this.state.salesChart.data,
                backgroundColor: COLORS.chart[1],
                borderRadius: 6,
                borderSkipped: false,
            }]},
            options: { ...COMMON_OPTIONS, plugins: { ...COMMON_OPTIONS.plugins, legend: { display: false } } },
        });

        // 2. Top 10 produits - Barres horizontales
        this.charts.topProducts = new ChartLib(ctx('topProductsChart'), {
            type: 'bar',
            data: {
                labels: this.state.topProducts.map(p => p.name),
                datasets: [{
                    label: 'CA (MAD)',
                    data: this.state.topProducts.map(p => p.amount),
                    backgroundColor: COLORS.chart[0],
                    borderRadius: 6,
                }],
            },
            options: {
                ...COMMON_OPTIONS,
                indexAxis: 'y',
                scales: { x: { ...COMMON_OPTIONS.scales.x, grid: { color: '#f0f0f0' } }, y: { ...COMMON_OPTIONS.scales.y, grid: { display: false } } },
            },
        });

        // 3. Dépenses par catégorie - Camembert
        this.charts.expenses = new ChartLib(ctx('expensesChart'), {
            type: 'doughnut',
            data: {
                labels: this.state.expensesChart.labels,
                datasets: [{ data: this.state.expensesChart.data, backgroundColor: COLORS.chart.slice(0, 6), borderWidth: 0 }],
            },
            options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'right', labels: { font: { size: 11 }, usePointStyle: true } }, tooltip: COMMON_OPTIONS.plugins.tooltip } },
        });

        // 4. Ventes par heure - Barres (heatmap style)
        this.charts.hourly = new ChartLib(ctx('hourlyChart'), {
            type: 'bar',
            data: { labels: this.state.hourlySales.labels, datasets: [{
                label: 'CA (MAD)',
                data: this.state.hourlySales.data,
                backgroundColor: (ctx) => {
                    const value = ctx.dataset.data[ctx.dataIndex];
                    const max = Math.max(...ctx.dataset.data);
                    const intensity = max ? value / max : 0;
                    return `rgba(44, 62, 80, ${0.3 + intensity * 0.7})`;
                },
                borderRadius: 3,
            }]},
            options: { ...COMMON_OPTIONS, plugins: { ...COMMON_OPTIONS.plugins, legend: { display: false } } },
        });

        // 5. Mix paiement - Donut
        this.charts.payment = new ChartLib(ctx('paymentChart'), {
            type: 'doughnut',
            data: {
                labels: this.state.paymentMix.labels,
                datasets: [{ data: this.state.paymentMix.data, backgroundColor: COLORS.chart.slice(0, 5), borderWidth: 0 }],
            },
            options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom', labels: { font: { size: 11 }, usePointStyle: true, padding: 15 } }, tooltip: COMMON_OPTIONS.plugins.tooltip } },
        });
    }

    /** Mettre à jour les données des graphiques existants */
    updateCharts() {
        // Avant le montage (ou si l'initialisation est encore en cours), les
        // graphiques n'existent pas : onMounted s'en charge juste après.
        if (!this.charts.sales) {
            return;
        }

        // Sales chart
        this.charts.sales.data.labels = this.state.salesChart.labels;
        this.charts.sales.data.datasets[0].data = this.state.salesChart.data;
        this.charts.sales.update('none');

        // Top products
        this.charts.topProducts.data.labels = this.state.topProducts.map(p => p.name);
        this.charts.topProducts.data.datasets[0].data = this.state.topProducts.map(p => p.amount);
        this.charts.topProducts.update('none');

        // Expenses
        this.charts.expenses.data.labels = this.state.expensesChart.labels;
        this.charts.expenses.data.datasets[0].data = this.state.expensesChart.data;
        this.charts.expenses.update('none');

        // Hourly
        this.charts.hourly.data.labels = this.state.hourlySales.labels;
        this.charts.hourly.data.datasets[0].data = this.state.hourlySales.data;
        this.charts.hourly.update('none');

        // Payment mix
        this.charts.payment.data.labels = this.state.paymentMix.labels;
        this.charts.payment.data.datasets[0].data = this.state.paymentMix.data;
        this.charts.payment.update('none');
    }

    /** Handlers UI */
    onShopChange(ev) {
        const shopId = parseInt(ev.target.value, 10);
        const shop = this.state.shops.find(s => s.id === shopId);
        if (shop) {
            this.state.currentShop = shop;
            this.loadData();
        }
    }

    onDateChange() {
        this.loadData();
    }

    onRefreshClick() {
        this.loadData();
    }

    /** Formatters pour le template */
    formatMoney(value) {
        return formatMAD(value);
    }

    formatNumber(value) {
        return (value || 0).toLocaleString('fr-MA');
    }

    formatPercent(value) {
        return (value || 0).toFixed(1) + '%';
    }

    getKpiColor(key) {
        const colors = {
            ca: 'primary', tickets: 'info', avg_basket: 'success',
            margin: 'success', margin_rate: 'success', expenses: 'warning',
            credit_balance: 'danger', credit_pending: 'warning',
            credit_overdue_count: 'danger', low_stock_count: 'danger',
        };
        return colors[key] || 'primary';
    }

    getKpiIcon(key) {
        const icons = {
            ca: 'fa-money-bill-wave', tickets: 'fa-receipt', avg_basket: 'fa-shopping-basket',
            margin: 'fa-chart-line', margin_rate: 'fa-percentage', expenses: 'fa-money-bill-wave',
            credit_balance: 'fa-hand-holding-usd', credit_pending: 'fa-clock',
            credit_overdue_count: 'fa-exclamation-triangle', low_stock_count: 'fa-boxes',
        };
        return icons[key] || 'fa-chart-bar';
    }

    getKpiLabel(key) {
        const labels = {
            ca: 'Chiffre d\'affaires', tickets: 'Nb tickets', avg_basket: 'Panier moyen',
            margin: 'Marge brute', margin_rate: 'Taux de marge', expenses: 'Dépenses',
            credit_balance: 'Solde carnet', credit_pending: 'Crédit en session',
            credit_overdue_count: 'Clients > 90% plafond', low_stock_count: 'Articles en rupture',
        };
        return labels[key] || key;
    }
}

HanoutDashboard.template = "hanout_gest.Dashboard";
HanoutDashboard.props = {
    shops: { type: Array, default: [] },
    currentShop: { type: Object, optional: true },
    dateFrom: { type: String, optional: true },
    dateTo: { type: String, optional: true },
    kpis: { type: Object, default: {} },
    salesChart: { type: Object, default: {} },
    topProducts: { type: Array, default: [] },
    expensesChart: { type: Object, default: {} },
    hourlySales: { type: Object, default: {} },
    paymentMix: { type: Object, default: {} },
};

// Enregistrer le composant pour utilisation dans les templates
registry.category("hanout_dashboard").add("main", HanoutDashboard);

// Enregistrer comme client action Odoo (tag "hanout_dashboard" dans l'action ir.actions.client)
registry.category("actions").add("hanout_dashboard", HanoutDashboard);