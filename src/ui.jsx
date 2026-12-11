// ui.jsx — shared pieces: icons, product artwork and small formatting helpers.
import catalog from './catalog.json';

export function Icon({ name, size = 20, stroke = 1.8 }) {
  const common = { width: size, height: size, viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: stroke, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true };
  const shapes = {
    search: <><circle cx="10.8" cy="10.8" r="6.8"/><path d="m16 16 4.5 4.5"/></>,
    bag: <><path d="M5 8h14l1 12H4L5 8Z"/><path d="M9 9V6a3 3 0 0 1 6 0v3"/></>,
    user: <><circle cx="12" cy="8" r="3.5"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/></>,
    arrow: <><path d="M5 12h14"/><path d="m13 6 6 6-6 6"/></>,
    chevron: <path d="m9 18 6-6-6-6"/>,
    close: <><path d="m6 6 12 12M18 6 6 18"/></>,
    plus: <><path d="M12 5v14M5 12h14"/></>,
    minus: <path d="M5 12h14"/>,
    check: <path d="m5 12 4 4L19 6"/>,
    heart: <path d="M20.8 8.8c0 5.1-8.8 10-8.8 10s-8.8-4.9-8.8-10a4.8 4.8 0 0 1 8.8-2.2 4.8 4.8 0 0 1 8.8 2.2Z"/>,
    chat: <><path d="M20 11.5a7.8 7.8 0 0 1-8 7.5 9.2 9.2 0 0 1-3.9-.8L4 20l1.3-3.3A7.2 7.2 0 0 1 4 12c0-4.1 3.6-7.5 8-7.5s8 3.1 8 7Z"/><path d="M8 12h.01M12 12h.01M16 12h.01"/></>,
    menu: <><path d="M4 7h16M4 12h16M4 17h16"/></>,
    truck: <><path d="M3 6h11v12H3zM14 10h4l3 3v5h-7z"/><circle cx="7.5" cy="19" r="1.5"/><circle cx="17.5" cy="19" r="1.5"/></>,
    box: <><path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="M3 8v9l9 5 9-5V8M12 13v9"/></>,
    sparkle: <><path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3Z"/><path d="m19 16 .8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16Z"/></>,
  };
  return <svg {...common}>{shapes[name] || shapes.sparkle}</svg>;
}

export function ProductArt({ kind, tone, compact = false }) {
  const art = {
    headphones: <><div className="headphone-arc"/><div className="headphone-cup left"/><div className="headphone-cup right"/><div className="headphone-band"/></>,
    earbuds: <><div className="earbud one"/><div className="earbud two"/><div className="earbud-case"/></>,
    speaker: <><div className="speaker-body"><i/><i/><i/></div></>,
    bag: <><div className="bag-strap"/><div className="bag-body"><span/></div></>,
    mug: <><div className="mug-handle"/><div className="mug-body"><span>☁</span></div></>,
    watch: <><div className="watch-strap top"/><div className="watch-face"><span>10:08</span><i/></div><div className="watch-strap bottom"/></>,
  };
  return <div className={`product-art ${tone} ${compact ? 'compact' : ''}`} aria-hidden="true"><span className="art-spark spark-a">✳</span><span className="art-spark spark-b">✦</span>{art[kind] || art.speaker}</div>;
}

// Artwork, colour and rating live in catalog.json (design data); prices, stock
// and descriptions come from the database. Products are matched by id.
const presentation = Object.fromEntries(catalog.map(item => [item.catalogId, item]));

export const stockLabel = (available) => {
  if (available <= 0) return 'Out of stock';
  if (available <= 5) return `Only ${available} left`;
  return 'In stock';
};

export function toUiProduct(p) {
  const look = presentation[p.id] || {};
  return {
    id: p.id,
    sku: p.sku,
    name: p.name,
    description: p.description || '',
    price: Number(p.price),
    currency: p.currency,
    category: p.category?.name || look.category || 'Shop',
    kind: look.kind || 'speaker',
    tone: look.tone || 'lavender',
    rating: look.rating ?? '4.8',
    oldPrice: look.oldPrice && look.oldPrice > Number(p.price) ? look.oldPrice : null,
    available: p.stock_available,
    inStock: p.in_stock,
    stock: stockLabel(p.stock_available),
  };
}

export const money = (value, currency = 'USD') =>
  Number(value).toLocaleString('en-US', { style: 'currency', currency });

export const ORDER_STATUS = {
  pending: 'Order received',
  confirmed: 'Confirmed',
  processing: 'Being packed',
  shipped: 'On its way',
  delivered: 'Delivered',
  cancelled: 'Cancelled',
  returned: 'Returned',
};
export const ACTIVE_STATUSES = ['pending', 'confirmed', 'processing', 'shipped'];
export const CANCELLABLE = ['pending', 'confirmed'];

export const formatDate = (iso) => new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });

export const AGENT_NAMES = {
  sales: 'Finder', support: 'Helper', inventory: 'Keeper', supervisor: 'Concierge', guardrail: 'Concierge',
};
