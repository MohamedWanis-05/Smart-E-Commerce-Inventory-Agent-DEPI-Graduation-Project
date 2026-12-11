import { useState } from 'react';

import { ACTIVE_STATUSES, CANCELLABLE, Icon, ORDER_STATUS, ProductArt, formatDate, money } from '../ui.jsx';

const STEPS = ['pending', 'processing', 'shipped', 'delivered'];
const STEP_LABELS = ['Placed', 'Packed', 'On its way', 'Delivered'];
const RETURN_LABEL = { requested: 'Return requested', approved: 'Return approved', rejected: 'Return declined', completed: 'Refunded' };

function Tracking({ status }) {
  const reached = status === 'confirmed' ? 0 : STEPS.indexOf(status);
  return <div className="tracking-track four">{STEPS.map((step, i) => <span key={step} className={i <= reached ? 'done' : ''}><i/></span>)}{STEP_LABELS.map(label => <small key={label}>{label}</small>)}</div>;
}

// The signed-in customer's real orders, with cancel, ask and return actions.
export default function OrdersPage({ user, orders, returns, productsById, loading, navigate, askInChat, cancelOrder }) {
  const [filter, setFilter] = useState('All');
  const [busyId, setBusyId] = useState(null);

  if (!user) {
    return <main className="inner-page wrap orders-page"><div className="inner-title-row"><div><span className="eyebrow">HERE’S THE LATEST</span><h1>Your orders<span>.</span></h1></div></div>
      <div className="empty-cart"><div className="empty-bag"><Icon name="truck" size={35}/><span>✳</span></div><h2>Sign in to see your orders.</h2><p>Track deliveries, cancel or start a return.</p><button className="btn dark" onClick={() => navigate('signin')}>Sign in <Icon name="arrow" size={16}/></button></div></main>;
  }

  const returnFor = Object.fromEntries(returns.map(r => [r.order_id, r]));
  const filtered = orders.filter(order => {
    if (filter === 'Active') return ACTIVE_STATUSES.includes(order.status);
    if (filter === 'Delivered') return order.status === 'delivered';
    if (filter === 'Returns') return order.status === 'returned' || returnFor[order.id];
    return true;
  });

  const cancel = async (id) => {
    setBusyId(id);
    try { await cancelOrder(id); } finally { setBusyId(null); }
  };

  return <main className="inner-page wrap orders-page"><div className="breadcrumbs"><button onClick={() => navigate('shop')}>Shop</button><span>/</span><span>Your orders</span></div>
    <div className="inner-title-row"><div><span className="eyebrow">HERE’S THE LATEST</span><h1>Your orders<span>.</span></h1></div><button className="text-link" onClick={() => navigate('chat')}>Need a hand? <Icon name="arrow" size={16}/></button></div>
    <div className="order-tabs">{['All', 'Active', 'Delivered', 'Returns'].map(name => <button onClick={() => setFilter(name)} className={name === filter ? 'active' : ''} key={name}>{name}</button>)}</div>
    <div className="orders-list">
      {loading && !orders.length && <p className="muted-note">Loading your orders…</p>}
      {!loading && !filtered.length && <p className="muted-note">{orders.length ? 'No orders in this view.' : 'No orders yet. Your first one will show up here.'}</p>}
      {filtered.map(order => {
        const ret = returnFor[order.id];
        const label = ret && order.status !== 'returned' ? RETURN_LABEL[ret.status] : ORDER_STATUS[order.status];
        const pill = order.status === 'delivered' && !ret ? 'delivered' : (ret || ['cancelled', 'returned'].includes(order.status)) ? 'returned' : '';
        return <article className="order-card" key={order.id} data-order-id={order.id}>
          <div className="order-top"><div><span className="eyebrow">ORDER #{order.id}</span><p>Placed {formatDate(order.created_at)}</p></div><span className={`status-pill ${pill}`}><i/>{label}</span></div>
          {ACTIVE_STATUSES.includes(order.status) && <Tracking status={order.status}/>}
          <div className="order-products">{order.items.map(line => {
            const product = productsById[line.product_id];
            return <div className="order-product" key={line.product_id}><div className="mini-art">{product && <ProductArt kind={product.kind} tone={product.tone} compact/>}</div><div><b>{line.name}</b><small>Qty {line.quantity} · {money(line.unit_price)}</small></div></div>;
          })}</div>
          <div className="order-foot"><span><small>Total</small><b>{money(order.total_amount)}</b></span><div>
            <button onClick={() => askInChat(`Where is order ${order.id}?`)}>Ask about this order <Icon name="arrow" size={15}/></button>
            {CANCELLABLE.includes(order.status) && <button disabled={busyId === order.id} onClick={() => cancel(order.id)}>{busyId === order.id ? 'Cancelling…' : 'Cancel order'}</button>}
            {order.status === 'delivered' && !ret && <button onClick={() => askInChat(`I would like to return order ${order.id}.`)}>Start a return <Icon name="arrow" size={15}/></button>}
          </div></div>
        </article>;
      })}
    </div>
  </main>;
}
