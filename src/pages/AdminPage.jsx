import { useCallback, useEffect, useRef, useState } from 'react';

import { api } from '../api.js';
import { Icon, ORDER_STATUS, ProductArt, formatDate, money } from '../ui.jsx';

const NEXT_STATUS = { pending: 'confirmed', confirmed: 'processing', processing: 'shipped', shipped: 'delivered' };
const NEXT_LABEL = { confirmed: 'Confirm', processing: 'Start packing', shipped: 'Mark shipped', delivered: 'Mark delivered' };
const PO_LABEL = { pending_approval: 'Awaiting approval', approved: 'Approved', ordered: 'Ordered', received: 'Received', cancelled: 'Rejected' };
const timeAgo = (iso) => {
  const minutes = Math.round((Date.now() - new Date(iso)) / 60000);
  if (minutes < 1) return 'Just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 24 ? `${hours} h ago` : formatDate(iso);
};

function PurchaseOrderCard({ po, productsById, onAction, busy }) {
  const waiting = po.status === 'pending_approval';
  return <section className="po-card" data-po-id={po.id}>
    <div className="po-title"><div><span className="eyebrow">{po.created_by === 'agent' ? 'A LITTLE NUDGE FROM KEEPER' : 'PURCHASE ORDER'}</span><h2>{waiting ? 'Ready for your okay?' : PO_LABEL[po.status]}</h2></div><span className={`status-pill ${po.status === 'received' ? 'delivered' : po.status === 'cancelled' ? 'returned' : ''}`}><i/>{PO_LABEL[po.status]}</span></div>
    <div className="po-summary"><div className="po-number">✳ <span>PO #{po.id}</span><small>{po.supplier_name} · {timeAgo(po.created_at)}</small></div>{po.notes && <p>{po.notes}</p>}</div>
    <div className="po-table"><div className="po-table-head"><span>PRODUCT</span><span>QUANTITY</span><span>UNIT COST</span><span>LINE TOTAL</span></div>
      {po.items.map(item => {
        const product = productsById[item.product_id];
        return <div className="po-row" key={item.product_id}><span><div className="po-art">{product && <ProductArt kind={product.kind} tone={product.tone} compact/>}</div><b>{item.name}</b></span><span>× {item.quantity}</span><span>{money(item.unit_cost)}</span><span>{money(item.line_total)}</span></div>;
      })}</div>
    <div className="po-total"><span>Total amount</span><b>{money(po.total_amount)}</b></div>
    <div className="po-actions">
      {waiting && <><button className="btn dark" disabled={busy} onClick={() => onAction(po.id, 'approve')}>Looks good, approve <Icon name="check" size={16}/></button><button className="btn outline" disabled={busy} onClick={() => onAction(po.id, 'reject')}>Reject</button></>}
      {po.status === 'approved' && <><button className="btn dark" disabled={busy} onClick={() => onAction(po.id, 'mark-ordered')}>Sent to supplier <Icon name="truck" size={16}/></button><button className="btn outline" disabled={busy} onClick={() => onAction(po.id, 'receive')}>Goods arrived</button></>}
      {po.status === 'ordered' && <button className="btn dark" disabled={busy} onClick={() => onAction(po.id, 'receive')}>Goods arrived, add to stock <Icon name="box" size={16}/></button>}
      {['received', 'cancelled'].includes(po.status) && <span className="po-result"><Icon name="check" size={17}/>{po.status === 'received' ? 'Stock updated' : 'Rejected'}</span>}
    </div>
  </section>;
}

// The shop dashboard. Admin only; every number comes from the API.
export default function AdminPage({ user, productsById, navigate, notify, refreshProducts }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState({ running: false, last_report: null });
  const poll = useRef(null);

  const load = useCallback(async () => {
    try {
      const [inventory, alerts, pos, orders, returns, reviewStatus] = await Promise.all([
        api.inventory(), api.alerts(), api.purchaseOrders(), api.adminOrders(), api.adminReturns(), api.reviewStatus(),
      ]);
      setData({ inventory, alerts, pos, orders, returns });
      setReview(reviewStatus);
      setError('');
      return reviewStatus;
    } catch (err) {
      setError(err.message);
      return null;
    }
  }, []);

  useEffect(() => {
    if (user?.role === 'admin') load();
    return () => window.clearTimeout(poll.current);
  }, [user, load]);

  if (!user || user.role !== 'admin') {
    return <main className="admin-page wrap"><div className="empty-cart"><div className="empty-bag"><Icon name="box" size={35}/><span>✳</span></div>
      <h2>{user ? 'This dashboard is for the store team.' : 'Sign in as an admin to open the dashboard.'}</h2>
      <p>{user ? 'Your account is a customer account.' : 'Use admin@souq.local in the demo.'}</p>
      <button className="btn dark" onClick={() => navigate(user ? 'shop' : 'signin')}>{user ? 'Back to the shop' : 'Sign in'} <Icon name="arrow" size={16}/></button></div></main>;
  }

  const act = async (fn, success) => {
    setBusy(true);
    try {
      await fn();
      if (success) notify(success);
      await load();
      refreshProducts();
    } catch (err) {
      notify(err.message);
    } finally {
      setBusy(false);
    }
  };

  const waitForReview = async () => {
    const status = await load();
    if (status?.running) poll.current = window.setTimeout(waitForReview, 2000);
    else if (status?.last_report) notify(`Stock check done: ${status.last_report.alerts_created} alert(s), ${status.last_report.drafts_created} purchase order(s).`);
  };
  const runReview = async () => {
    try {
      await api.startReview();
      setReview(r => ({ ...r, running: true }));
      notify('Keeper is checking the stock…');
      poll.current = window.setTimeout(waitForReview, 1500);
    } catch (err) {
      notify(err.message);
    }
  };

  const poAction = (id, action) => {
    const body = action === 'reject' ? { reason: 'Rejected from the dashboard' } : undefined;
    const message = { approve: `PO #${id} approved.`, reject: `PO #${id} rejected.`, 'mark-ordered': `PO #${id} marked as ordered.`, receive: `PO #${id} received: stock updated.` }[action];
    act(() => api.poAction(id, action, body), message);
  };

  if (!data) {
    return <main className="admin-page wrap"><div className="admin-heading"><div><span className="eyebrow">YOUR SHOP, WORKING QUIETLY</span><h1>Hello<span>.</span></h1><p>{error || 'Loading your shop…'}</p></div></div></main>;
  }

  const { inventory, alerts, pos, orders, returns } = data;
  const lowStock = inventory.filter(row => row.is_low && row.is_active);
  const pending = pos.filter(po => po.status === 'pending_approval');
  const inProgress = pos.filter(po => ['approved', 'ordered'].includes(po.status));
  const recentDone = pos.filter(po => ['received', 'cancelled'].includes(po.status)).slice(0, 2);
  const activeOrders = orders.filter(o => NEXT_STATUS[o.status]);
  const openReturns = returns.filter(r => ['requested', 'approved'].includes(r.status));
  const report = review.last_report;
  const hour = new Date().getHours();

  return <main className="admin-page wrap">
    <div className="admin-heading"><div><span className="eyebrow">YOUR SHOP, WORKING QUIETLY</span><h1>Good {hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'}<span>.</span></h1><p>Here’s what your little shop has been up to.</p></div>
      <button className="btn dark" disabled={review.running} onClick={runReview}>{review.running ? 'Keeper is checking…' : 'Run stock check'} <Icon name="sparkle" size={16}/></button></div>
    {error && <p className="form-error">{error}</p>}

    <div className="admin-metrics">
      <div><span className="metric-icon lavender-bg"><Icon name="box"/></span><small>IN YOUR SHOP</small><strong>{inventory.filter(r => r.is_active).length}</strong><span>products</span><em>{inventory.reduce((s, r) => s + r.available, 0)} units in stock</em></div>
      <div><span className="metric-icon lime-bg"><Icon name="bag"/></span><small>ON THE MOVE</small><strong>{activeOrders.length}</strong><span>open orders</span><em>{orders.length} orders in total</em></div>
      <div><span className="metric-icon pink-bg"><Icon name="sparkle"/></span><small>NEEDS A LOOK</small><strong>{alerts.length}</strong><span>stock alerts</span><em className={lowStock.length ? 'attention' : ''}>{lowStock.length} product(s) low on stock</em></div>
      <div><span className="metric-icon peach-bg"><Icon name="chat"/></span><small>WAITING FOR YOU</small><strong>{pending.length}</strong><span>purchase orders</span><em>{openReturns.length} open return(s)</em></div>
    </div>

    <div className="admin-content"><div className="admin-main">
      {pending.length === 0 && inProgress.length === 0 && <section className="po-card"><div className="po-title"><div><span className="eyebrow">A LITTLE NUDGE FROM KEEPER</span><h2>Nothing waiting for you</h2></div></div><p className="po-explain"><span>✳</span> Run a stock check: Keeper drafts purchase orders for anything running low, and they wait here for your okay.</p></section>}
      {[...pending, ...inProgress, ...recentDone].map(po => <PurchaseOrderCard key={po.id} po={po} productsById={productsById} onAction={poAction} busy={busy}/>)}

      <section className="po-card"><div className="po-title"><div><span className="eyebrow">ORDERS TO MOVE ALONG</span><h2>Open orders</h2></div></div>
        {activeOrders.length === 0 ? <p className="po-explain"><span>✳</span> No open orders right now.</p> : <div className="admin-table">{activeOrders.slice(0, 8).map(order => <div className="admin-row" key={order.id} data-admin-order={order.id}>
          <span><b>#{order.id}</b><small>{order.items.map(i => `${i.quantity} × ${i.name}`).join(', ')}</small></span>
          <span>{money(order.total_amount)}</span><span className="status-pill"><i/>{ORDER_STATUS[order.status]}</span>
          <span className="row-actions"><button className="btn dark small" disabled={busy} onClick={() => act(() => api.setOrderStatus(order.id, NEXT_STATUS[order.status]), `Order #${order.id}: ${ORDER_STATUS[NEXT_STATUS[order.status]]}.`)}>{NEXT_LABEL[NEXT_STATUS[order.status]]}</button>
            {order.status !== 'shipped' && <button className="btn outline small" disabled={busy} onClick={() => act(() => api.setOrderStatus(order.id, 'cancelled'), `Order #${order.id} cancelled; stock returned.`)}>Cancel</button>}</span>
        </div>)}</div>}
      </section>

      {openReturns.length > 0 && <section className="po-card"><div className="po-title"><div><span className="eyebrow">RETURNS</span><h2>Return requests</h2></div></div><div className="admin-table">{openReturns.map(ret => <div className="admin-row" key={ret.id}>
        <span><b>Return #{ret.id}</b><small>Order #{ret.order_id}{ret.reason ? ` · ${ret.reason}` : ''}</small></span><span>{timeAgo(ret.created_at)}</span><span className="status-pill returned"><i/>{ret.status}</span>
        <span className="row-actions">{ret.status === 'requested' && <button className="btn dark small" disabled={busy} onClick={() => act(() => api.setReturnStatus(ret.id, 'approved'), `Return #${ret.id} approved.`)}>Approve</button>}
          {ret.status === 'approved' && <button className="btn dark small" disabled={busy} onClick={() => act(() => api.setReturnStatus(ret.id, 'completed'), `Return #${ret.id} completed; stock returned.`)}>Item received</button>}
          <button className="btn outline small" disabled={busy} onClick={() => act(() => api.setReturnStatus(ret.id, 'rejected'), `Return #${ret.id} rejected.`)}>Reject</button></span>
      </div>)}</div></section>}
    </div>

    <aside className="activity-card"><div className="activity-title"><div><span className="eyebrow">THE QUIETLY GOOD WORK</span><h2>Keeper’s notes</h2></div></div>
      <div className="activity-feed">
        {report && <div><span className="feed-dot lime-dot"/><p><b>Last stock check</b><small>{report.products_checked} products checked · {report.alerts_created} alert(s) · {report.drafts_created} purchase order(s)</small><em>{report.finished_at ? timeAgo(report.finished_at) : report.status}</em></p></div>}
        {alerts.slice(0, 6).map(alert => <div key={alert.id}><span className={`feed-dot ${alert.severity === 'critical' ? 'orange' : 'pink-dot'}`}/><p><b>{alert.product_name}: {alert.severity}</b><small>{alert.reason}</small><em>{timeAgo(alert.created_at)}</em></p></div>)}
        {!report && !alerts.length && <div><span className="feed-dot purple-dot"/><p><b>All quiet</b><small>No open stock alerts.</small></p></div>}
      </div>
      <div className="activity-title low-stock-title"><div><span className="eyebrow">RUNNING LOW</span></div></div>
      <div className="activity-feed">{lowStock.length ? lowStock.map(row => <div key={row.product_id}><span className="feed-dot orange"/><p><b>{row.name}</b><small>{row.available} available · reorder point {row.reorder_point}{row.open_purchase_orders ? ' · PO in progress' : ''}</small></p></div>) : <div><span className="feed-dot lime-dot"/><p><b>Everything is stocked</b></p></div>}</div>
    </aside></div>
    <div className="admin-footer"><span>✳ &nbsp; Keeper also checks the stock every hour on its own.</span><button onClick={() => navigate('shop')}>Visit your storefront <Icon name="arrow" size={14}/></button></div>
  </main>;
}
