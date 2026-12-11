import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { ApiError, api, getToken, setToken } from './api.js';
import AdminPage from './pages/AdminPage.jsx';
import ChatPage from './pages/ChatPage.jsx';
import OrdersPage from './pages/OrdersPage.jsx';
import SignInPage from './pages/SignInPage.jsx';
import { Icon, ProductArt, money, toUiProduct } from './ui.jsx';

// Guest cart (before signing in) lives in the browser; it moves to the server
// cart when the customer signs in. Signed-in carts live in the database.
const GUEST_CART_KEY = 'souq-guest-cart';
const chatKey = (user) => `souq-chat-session:${user ? user.id : 'guest'}`;
const readJson = (key, fallback) => {
  try { const saved = localStorage.getItem(key); return saved ? JSON.parse(saved) : fallback; } catch { return fallback; }
};
const writeJson = (key, value) => {
  try { if (value === null) localStorage.removeItem(key); else localStorage.setItem(key, JSON.stringify(value)); } catch { /* ignore */ }
};
const safeGuestCart = (value) => Array.isArray(value)
  ? value.filter(line => line && Number.isInteger(line.productId) && Number.isInteger(line.quantity) && line.quantity > 0)
  : [];

// Chat history saved on the server, turned back into chat bubbles.
const toBubble = (m, productsById) => m.role === 'user'
  ? { from: 'you', text: m.content }
  : { from: 'agent', agent: m.agent_name, text: m.content,
      products: (m.details?.products || []).map(id => productsById[id]).filter(Boolean) };

function App() {
  const [page, setPage] = useState('shop');
  const [user, setUser] = useState(null);
  const [products, setProducts] = useState([]);
  const [productsLoading, setProductsLoading] = useState(true);
  const [productsError, setProductsError] = useState('');
  const [guestCart, setGuestCart] = useState(() => safeGuestCart(readJson(GUEST_CART_KEY, [])));
  const [serverCart, setServerCart] = useState(null);
  const [orders, setOrders] = useState([]);
  const [returns, setReturns] = useState([]);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [placing, setPlacing] = useState(false);
  const [checkoutError, setCheckoutError] = useState('');
  const [afterSignIn, setAfterSignIn] = useState('shop');
  const [category, setCategory] = useState('All');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('featured');
  const [selected, setSelected] = useState(null);
  const [toast, setToast] = useState('');
  const [chatInput, setChatInput] = useState('');
  const [chatMessages, setChatMessages] = useState([]);
  const [chatSession, setChatSession] = useState(null);
  const [sending, setSending] = useState(false);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [showAllProducts, setShowAllProducts] = useState(false);
  const [scrollTarget, setScrollTarget] = useState('');
  const chatRequest = useRef(null);
  const modalRef = useRef(null);
  const priorFocus = useRef(null);
  const toastTimer = useRef(null);

  const notify = useCallback((message) => {
    setToast(message);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(''), 3200);
  }, []);
  const navigate = (next) => { setPage(next); setSelected(null); setMobileMenu(false); window.scrollTo({ top: 0, behavior: 'smooth' }); };

  const productsById = useMemo(() => Object.fromEntries(products.map(p => [p.id, p])), [products]);

  // ---- loading -------------------------------------------------------------
  const loadProducts = useCallback(async () => {
    setProductsLoading(true);
    try {
      const page = await api.products();
      setProducts(page.items.map(toUiProduct));
      setProductsError('');
    } catch (err) {
      setProductsError(err.message);
    } finally {
      setProductsLoading(false);
    }
  }, []);

  const loadAccount = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const [cart, myOrders, myReturns] = await Promise.all([api.cart(), api.orders(), api.returns()]);
      setServerCart(cart); setOrders(myOrders); setReturns(myReturns);
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 401)) notify(err.message);
    } finally {
      setOrdersLoading(false);
    }
  }, [notify]);

  const signOut = useCallback(() => {
    chatRequest.current?.abort();
    setToken(null); setUser(null); setServerCart(null); setOrders([]); setReturns([]);
    setChatMessages([]); setChatSession(readJson(chatKey(null), null));
  }, []);

  useEffect(() => { loadProducts(); }, [loadProducts]);

  // Restore the session from a saved token.
  useEffect(() => {
    if (!getToken()) { setChatSession(readJson(chatKey(null), null)); return; }
    api.me().then(me => { setUser(me); setChatSession(readJson(chatKey(me), null)); })
      .catch(() => { setToken(null); setChatSession(readJson(chatKey(null), null)); });
  }, []);
  useEffect(() => { if (user) loadAccount(); }, [user, loadAccount]);

  // Restore the chat conversation from the server.
  useEffect(() => {
    if (!chatSession || chatMessages.length || !products.length) return;
    api.chatMessages(chatSession)
      .then(rows => setChatMessages(rows.map(m => toBubble(m, productsById))))
      .catch(() => { setChatSession(null); writeJson(chatKey(user), null); });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [chatSession, products.length]);

  const onSignedIn = async ({ access_token, user: me }) => {
    setToken(access_token);
    // Move the guest bag into the account.
    for (const line of guestCart) {
      try { await api.addToCart(line.productId, line.quantity); } catch { /* sold out or gone */ }
    }
    setGuestCart([]); writeJson(GUEST_CART_KEY, null);
    setChatMessages([]); setChatSession(readJson(chatKey(me), null));
    setUser(me);
    notify(`Welcome, ${me.full_name.split(' ')[0]}!`);
    navigate(me.role === 'admin' && afterSignIn === 'shop' ? 'admin' : afterSignIn);
    setAfterSignIn('shop');
  };

  // ---- shop effects (unchanged from the original design) --------------------
  useEffect(() => {
    if (page !== 'shop' || !scrollTarget) return;
    const target = scrollTarget;
    requestAnimationFrame(() => document.getElementById(target)?.scrollIntoView({ behavior: 'smooth' }));
    setScrollTarget('');
  }, [page, scrollTarget]);

  useEffect(() => {
    if (!selected) return;
    priorFocus.current = document.activeElement;
    const modal = modalRef.current;
    modal?.querySelector('.modal-close')?.focus();
    const onKeyDown = (event) => {
      if (event.key === 'Escape') { setSelected(null); return; }
      if (event.key !== 'Tab' || !modal) return;
      const focusable = [...modal.querySelectorAll('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),[tabindex]:not([tabindex="-1"])')];
      if (!focusable.length) return;
      const first = focusable[0]; const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => { document.removeEventListener('keydown', onKeyDown); priorFocus.current?.focus?.(); };
  }, [selected]);

  // ---- cart ----------------------------------------------------------------
  const cartEntries = useMemo(() => {
    if (user && serverCart) {
      return serverCart.items.map(item => ({ key: item.id, quantity: item.quantity, product: productsById[item.product_id] }))
        .filter(line => line.product);
    }
    return guestCart.map(line => ({ key: line.productId, quantity: line.quantity, product: productsById[line.productId] }))
      .filter(line => line.product);
  }, [user, serverCart, guestCart, productsById]);
  const count = cartEntries.reduce((sum, line) => sum + line.quantity, 0);
  const subtotal = cartEntries.reduce((sum, line) => sum + line.product.price * line.quantity, 0);

  const saveGuestCart = (next) => { setGuestCart(next); writeJson(GUEST_CART_KEY, next); };

  const addToCart = async (productId, quantity = 1) => {
    const product = productsById[productId];
    if (!product) return;
    if (user) {
      try { setServerCart(await api.addToCart(productId, quantity)); notify('Added to your bag'); }
      catch (err) { notify(err.message); }
      return;
    }
    const existing = guestCart.find(line => line.productId === productId);
    const wanted = (existing?.quantity || 0) + quantity;
    if (wanted > product.available) { notify(`Only ${product.available} of ${product.name} available`); return; }
    saveGuestCart(existing ? guestCart.map(line => line.productId === productId ? { ...line, quantity: wanted } : line)
      : [...guestCart, { productId, quantity }]);
    notify('Added to your bag');
  };

  const changeQuantity = async (key, delta) => {
    const line = cartEntries.find(entry => entry.key === key);
    if (!line) return;
    const next = line.quantity + delta;
    if (user) {
      try { setServerCart(next > 0 ? await api.updateCartItem(key, next) : await api.removeCartItem(key)); }
      catch (err) { notify(err.message); }
      return;
    }
    saveGuestCart(guestCart.map(g => g.productId === key ? { ...g, quantity: next } : g).filter(g => g.quantity > 0));
  };

  const removeFromCart = async (key) => {
    if (user) {
      try { setServerCart(await api.removeCartItem(key)); } catch (err) { notify(err.message); return; }
    } else {
      saveGuestCart(guestCart.filter(g => g.productId !== key));
    }
    notify('Removed from your bag');
  };

  const placeOrder = async () => {
    if (!cartEntries.length) return;
    if (!user) { setAfterSignIn('cart'); notify('Sign in to place your order. Your bag comes with you.'); navigate('signin'); return; }
    const form = document.getElementById('delivery-form');
    if (!form?.reportValidity()) return;
    const f = new FormData(form);
    const address = `${f.get('name')}, ${f.get('phone')}\n${f.get('street')}\n${f.get('city')} ${f.get('postal')}`;
    setPlacing(true); setCheckoutError('');
    try {
      const order = await api.placeOrder(address);
      await Promise.all([loadAccount(), loadProducts()]);
      navigate('orders');
      notify(`Order #${order.id} placed. Thank you!`);
    } catch (err) {
      setCheckoutError(err.message);
      loadProducts(); loadAccount();
    } finally {
      setPlacing(false);
    }
  };

  const cancelOrder = async (id) => {
    try {
      await api.cancelOrder(id);
      notify(`Order #${id} cancelled.`);
      await Promise.all([loadAccount(), loadProducts()]);
    } catch (err) { notify(err.message); }
  };

  // ---- chat (Supervisor) ---------------------------------------------------
  const startNewChat = () => {
    chatRequest.current?.abort();
    chatRequest.current = null;
    setSending(false);
    setChatMessages([]);
    setChatSession(null);
    writeJson(chatKey(user), null);
  };

  const sendChat = async (text = chatInput) => {
    const message = text.trim();
    if (!message || chatRequest.current) return;
    const controller = new AbortController();
    chatRequest.current = controller;
    setSending(true);
    setChatMessages(prev => [...prev, { from: 'you', text: message }]);
    setChatInput('');
    try {
      const result = await api.chat(message, chatSession, controller.signal);
      if (controller.signal.aborted) return;
      setChatSession(result.session_id);
      writeJson(chatKey(user), result.session_id);
      setChatMessages(prev => [...prev, {
        from: 'agent', agent: result.agent, text: result.reply, products: result.products,
        orders: result.orders, returns: result.returns, sources: result.sources,
      }]);
      if (result.returns?.length || result.orders?.length) loadAccount();
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err instanceof ApiError && err.status === 404) { setChatSession(null); writeJson(chatKey(user), null); }
      setChatMessages(prev => [...prev, { from: 'agent', error: true, text: err.status === 401 ? 'Your session expired. Please sign in again.' : `Sorry, something went wrong: ${err.message}` }]);
    } finally {
      if (chatRequest.current === controller) { chatRequest.current = null; setSending(false); }
    }
  };

  const askInChat = (message) => { navigate('chat'); sendChat(message); };

  // ---- product search on the shelf (local filter over live products) -------
  const visibleProducts = useMemo(() => {
    const words = query.trim().toLowerCase();
    const budget = words.match(/(?:under|below|less than|تحت)\s*\$?\s*(\d{2,4})/);
    const text = words.replace(/(?:under|below|less than|تحت)\s*\$?\s*\d{2,4}/, '').replace(/\$/g, '').trim();
    const terms = text.split(/\s+/).filter(word => word.length > 2 && !['for', 'the', 'and', 'with'].includes(word));
    let items = products.filter(p => {
      if (category !== 'All' && p.category !== category) return false;
      if (budget && p.price >= Number(budget[1])) return false;
      if (!terms.length) return true;
      const haystack = `${p.name} ${p.category} ${p.description} ${p.kind}`.toLowerCase();
      return terms.some(term => haystack.includes(term.replace(/s$/, '')));
    });
    if (sort === 'price-low') items = [...items].sort((a, b) => a.price - b.price);
    if (sort === 'price-high') items = [...items].sort((a, b) => b.price - a.price);
    return items;
  }, [products, category, query, sort]);

  const navLinks = [['shop', 'Shop'], ['team', 'The team'], ['orders', 'Orders'], ['returns', 'Returns']];
  const renderNav = () => <>
    <header className="topbar">
      <button className="mobile-menu-icon icon-btn" onClick={() => setMobileMenu(!mobileMenu)} aria-label="Toggle menu"><Icon name={mobileMenu ? 'close' : 'menu'} /></button>
      <button className="brand" onClick={() => navigate('shop')}><span className="brand-mark">S</span><span className="brand-name">Smart <span className="brand-dot">Commerce</span></span></button>
      <nav className={`main-nav ${mobileMenu ? 'open' : ''}`} aria-label="Main navigation">
        {navLinks.map(([key, label]) => <button key={key} className={page === key ? 'active' : ''} onClick={() => key === 'returns' ? askInChat('I want to return an item.') : key === 'team' ? (page === 'shop' ? document.getElementById('team')?.scrollIntoView({ behavior: 'smooth' }) : (setScrollTarget('team'), navigate('shop'))) : navigate(key)}>{label}</button>)}
      </nav>
      <div className="nav-actions">
        {(!user || user.role === 'admin') && <button className="admin-link" onClick={() => navigate('admin')}>For your shop <span>↗</span></button>}
        <button className={`icon-btn account-btn ${user ? 'signed-in' : ''}`} onClick={() => navigate('signin')} aria-label={user ? `Account: ${user.full_name}` : 'Sign in'}>{user ? <span className="account-initial">{user.full_name[0]}</span> : <Icon name="user" />}</button>
        <button className="bag-btn" onClick={() => navigate('cart')}><Icon name="bag" size={18}/><span>Bag</span><b>{count}</b></button>
      </div>
    </header>
    <div className="mobile-nav-bar"><button onClick={() => navigate('shop')}><Icon name="box"/><span>Shop</span></button><button onClick={() => navigate('chat')}><Icon name="chat"/><span>Chat</span></button><button onClick={() => navigate('orders')}><Icon name="truck"/><span>Orders</span></button><button onClick={() => navigate('signin')}><Icon name="user"/><span>Me</span></button></div>
  </>;

  const productCard = (p, index = 0) => <article className={`product-card card-${index % 4}`} key={p.id} data-product-id={p.id}>
    <button className="favorite" aria-label={`Save ${p.name}`} onClick={(e) => { e.currentTarget.classList.toggle('saved'); notify('Saved to your favorites'); }}><Icon name="heart" size={19}/></button>
    <button className="product-open" onClick={() => setSelected(p)} aria-label={`View ${p.name}`}><ProductArt kind={p.kind} tone={p.tone}/></button>
    <div className="product-copy"><div className="product-kicker"><span>{p.category}</span><span className="rating">★ {p.rating}</span></div><button className="product-name" onClick={() => setSelected(p)}>{p.name}</button>
      <div className="product-bottom"><div><strong>{money(p.price)}</strong>{p.oldPrice && <del>{money(p.oldPrice)}</del>}</div><button className="add-btn" disabled={p.available <= 0} onClick={() => addToCart(p.id)}>{p.available > 0 ? <>Add <Icon name="plus" size={15}/></> : 'Sold out'}</button></div>
      <p className={`stock-note ${p.available <= 5 ? 'low' : ''}`}><i/> {p.stock}</p>
    </div>
  </article>;

  const shop = () => <main className="shop-page reference-shop">
    <section className="hero wrap"><div className="hero-copy"><span className="eyebrow"><i/> SMART E-COMMERCE & INVENTORY AGENT</span><h1>Shop by<br/>what you<br/><em>mean.</em></h1><p className="hero-desc">Describe the thing, not the keyword. Our agents find it, track it, return it and restock it while you browse.</p><form className="search-box" onSubmit={e => { e.preventDefault(); document.getElementById('discover')?.scrollIntoView({ behavior: 'smooth' }); }}><Icon name="search" size={20}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder="noise-cancelling headphones under $200" aria-label="Search products by meaning"/><button type="submit" aria-label="Search"><Icon name="arrow" size={20}/></button></form><div className="prompt-chips"><button className="prompt prompt-0" onClick={() => { setQuery('a gift for a runner'); document.getElementById('discover')?.scrollIntoView({ behavior: 'smooth' }); }}>a gift for a runner</button><button className="prompt prompt-1" onClick={() => { askInChat('Where is my last order?'); }}>where is my order?</button><button className="prompt prompt-2" onClick={() => { askInChat('What is your return policy?'); }}>return policy</button></div></div>
      <div className="hero-visual"><div className="orbit orbit-one"/><div className="orbit orbit-two"/><div className="float-shape shape-star">✳</div><div className="float-shape shape-burst">✦</div><div className="assistant-card"><div className="assistant-head"><span className="assistant-avatar"><Icon name="sparkle" size={18}/></span><div><b>Your shopping team</b><small><i/> Here for you, always</small></div><span className="dots">•••</span></div><div className="chat-line you-line">I need noise cancelling under $200</div><div className="chat-line agent-line"><span>Got just the thing.</span><b>{productsById[1]?.name || 'Sony WH-CH720N'}</b><small>Lightweight, lovely sound. {money(productsById[1]?.price ?? 149.99)}</small><button onClick={() => addToCart(1)}>See the headphones <Icon name="arrow" size={14}/></button></div><div className="assistant-foot"><span className="tiny-star">✳</span> Search by meaning, not just matching words</div></div><div className="hero-sticker sticker-lime">Finder<br/>finds it <span>⌕</span></div><div className="hero-sticker sticker-peach">Helper<br/>tracks it <span>↗</span></div><div className="hero-note">Keeper keeps<br/>it in stock <span>✿</span></div></div>
    </section>
    <section className="discovery wrap" id="discover"><div className="section-heading"><div><span className="eyebrow">A LITTLE HELP, A LOT OF HEART</span><h2>Search that gets you<span className="heading-period">.</span></h2><p>Tell us what you're looking for. We'll take it from there.</p></div></div><div className="meaning-grid"><button onClick={() => { setQuery('noise cancelling under $200'); document.getElementById('shelf')?.scrollIntoView({ behavior: 'smooth' }); }}><span>01</span><div><b>Noise cancelling</b><small>Under $200</small></div><Icon name="arrow" size={16}/></button><button onClick={() => { setQuery('wireless headphones under $200'); document.getElementById('shelf')?.scrollIntoView({ behavior: 'smooth' }); }}><span>02</span><div><b>Wireless</b><small>Under $200</small></div><Icon name="arrow" size={16}/></button><button onClick={() => { setQuery('compact speaker'); document.getElementById('shelf')?.scrollIntoView({ behavior: 'smooth' }); }}><span>03</span><div><b>Compact</b><small>For little spaces</small></div><Icon name="arrow" size={16}/></button><button className="return-tile" onClick={() => navigate('chat')}><span>↩</span><div><b>Start a return</b><small>We're right here</small></div><Icon name="arrow" size={16}/></button></div></section>
    <section className="shelf-section" id="shelf"><div className="wrap"><div className="section-heading"><div><span className="eyebrow">A FEW THINGS WE LOVE</span><h2>Fresh pebbles<span className="heading-period">.</span></h2><p>Good things, in stock and ready to go.</p></div><div className="discovery-tools"><label><Icon name="search" size={17}/><input placeholder="Search the shop" value={query} onChange={e => setQuery(e.target.value)}/></label><select value={sort} onChange={e => setSort(e.target.value)} aria-label="Sort products"><option value="featured">Our picks</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option></select></div></div><div className="category-tabs">{['All','Audio','Outdoors','Home','Tech'].map(item => <button key={item} className={category === item ? 'selected' : ''} onClick={() => setCategory(item)}>{item}</button>)}</div><div className="product-grid">{productsError ? <div className="empty-search"><span>✳</span><h3>The shop is taking a breather</h3><p>{productsError}</p><button className="btn dark" onClick={loadProducts}>Try again <Icon name="arrow" size={16}/></button></div> : visibleProducts.length ? visibleProducts.slice(0, showAllProducts ? visibleProducts.length : 3).map((p,i) => productCard(p,i)) : <div className="empty-search"><span>✳</span><h3>Nothing here just yet</h3><p>Try another search, or ask your shopping team.</p><button className="btn dark" onClick={() => navigate('chat')}>Ask our assistant <Icon name="arrow" size={16}/></button></div>}</div><div className="browse-more"><span>{productsLoading ? 'Loading the shelves…' : 'Live stock from the warehouse'}</span><button onClick={() => { if (showAllProducts) { setShowAllProducts(false); } else { setCategory('All'); setQuery(''); setShowAllProducts(true); } }}>{showAllProducts ? 'Show fewer' : 'See all the good stuff'} <Icon name="arrow" size={16}/></button></div></div></section>
    <section className="why-band wrap" id="team"><div className="why-intro"><span className="eyebrow">A SMALL TEAM BEHIND EVERY CHAT</span><h2>A small team<br/>behind every chat<span>.</span></h2><p>Every message reaches the right person on the team, and every reply is checked before you see it.</p></div><div className="agent-grid"><div className="agent-tile concierge"><span className="agent-emoji">☀</span><small>LISTENS FIRST</small><h3>Concierge</h3><p>Brings in the right specialist.</p></div><div className="agent-tile finder"><span className="agent-emoji">⌕</span><small>SEARCH BY MEANING</small><h3>Finder</h3><p>Finds products by meaning.</p></div><div className="agent-tile helper"><span className="agent-emoji">↗</span><small>ORDERS, RETURNS, FAQS</small><h3>Helper</h3><p>Tracks orders and starts returns.</p></div><div className="agent-tile keeper"><span className="agent-emoji">✿</span><small>ALWAYS IN STOCK</small><h3>Keeper</h3><p>Keeps shelves stocked behind the scenes.</p></div></div></section>
  </main>;

  const cartPage = () => <main className="inner-page wrap"><div className="breadcrumbs"><button onClick={() => navigate('shop')}>Shop</button><span>/</span><span>Your bag</span></div><div className="inner-title-row"><div><span className="eyebrow">GOOD THINGS, GATHERED</span><h1>Your bag<span>.</span></h1></div><span className="item-count">{count} {count === 1 ? 'lovely thing' : 'lovely things'}</span></div>
    {!cartEntries.length ? <div className="empty-cart"><div className="empty-bag"><Icon name="bag" size={35}/><span>✳</span></div><h2>Your bag is taking a little break.</h2><p>Let's find something you'll love.</p><button className="btn dark" onClick={() => navigate('shop')}>Back to the good stuff <Icon name="arrow" size={16}/></button></div> : <div className="cart-layout"><section className="cart-list"><div className="list-header"><span>ITEM</span><span>QUANTITY</span><span>TOTAL</span></div>{cartEntries.map(({ product: p, quantity, key }) => <article className="cart-row" key={key} data-cart-product={p.id}><button className="cart-art" onClick={() => setSelected(p)}><ProductArt kind={p.kind} tone={p.tone} compact/></button><div className="cart-info"><span className="eyebrow">{p.category}</span><button onClick={() => setSelected(p)}>{p.name}</button><span>{money(p.price)}{quantity > p.available && <em className="stock-warning"> · only {p.available} left</em>}</span><button className="remove-btn" onClick={() => removeFromCart(key)}>Remove</button></div><div className="quantity-stepper"><button onClick={() => changeQuantity(key, -1)} aria-label="Decrease quantity"><Icon name="minus" size={15}/></button><span>{quantity}</span><button disabled={quantity >= p.available} onClick={() => changeQuantity(key, 1)} aria-label="Increase quantity"><Icon name="plus" size={15}/></button></div><strong className="line-total">{money(p.price * quantity)}</strong></article>)}<div className="delivery-promise"><span><Icon name="truck" size={20}/></span><div><b>A little something on us</b><p>Your order ships free. Arrives in 3–5 business days.</p></div><Icon name="check" size={17}/></div></section>
      <aside className="order-summary"><span className="eyebrow">THE NUMBERS, NICE AND SIMPLE</span><h2>Delivery &amp; summary</h2><form id="delivery-form" className="delivery-form" onSubmit={e => e.preventDefault()}><label>Full name<input name="name" required autoComplete="name" placeholder="Your full name" defaultValue={user?.full_name || ''}/></label><label>Phone number<input name="phone" type="tel" required autoComplete="tel" placeholder="+20 10 0000 0000"/></label><label>Street address<input name="street" required autoComplete="street-address" placeholder="Street and number"/></label><div><label>City<input name="city" required autoComplete="address-level2" placeholder="City"/></label><label>Postal code<input name="postal" required autoComplete="postal-code" placeholder="ZIP / postal"/></label></div></form><div className="summary-lines"><div><span>Subtotal</span><b>{money(subtotal)}</b></div><div><span>Shipping</span><b className="free">On us</b></div><div><span>Taxes</span><small>Calculated at checkout</small></div></div><div className="summary-total"><span>Total</span><strong>{money(subtotal)}</strong></div>{checkoutError && <p className="form-error" role="alert">{checkoutError}</p>}<button className="btn dark full" disabled={placing} onClick={placeOrder}>{placing ? 'Placing your order…' : user ? 'Place your order' : 'Sign in to order'} <Icon name="arrow" size={17}/></button><p className="demo-note"><Icon name="sparkle" size={14}/> Pay on delivery · no card needed</p><div className="secure-note"><span>♡</span> Kind, secure, and always here to help.</div></aside></div>}
    <div className="cart-reassurance"><div><span>✿</span><p><b>Easy returns</b><br/>Take 30 days to decide.</p></div><div><span>☁</span><p><b>Free shipping</b><br/>A little gift, from us to you.</p></div><div><span>♥</span><p><b>Real human help</b><br/>We’re always right here.</p></div></div>
  </main>;

  const footer = () => <footer className="footer wrap"><div className="footer-top"><div><button className="brand footer-brand" onClick={() => navigate('shop')}><span className="brand-mark">S</span><span className="brand-name">Smart Commerce<span className="brand-dot">.</span></span></button><p>Find your next favorite.<br/>We'll take it from here.</p></div><div className="footer-links"><div><b>THE GOOD STUFF</b><button onClick={() => navigate('shop')}>Shop</button><button onClick={() => navigate('chat')}>Ask your team</button><button onClick={() => navigate('orders')}>Your orders</button></div><div><b>HERE TO HELP</b><button onClick={() => navigate('chat')}>Returns & exchanges</button><button onClick={() => navigate('chat')}>Get in touch</button><button onClick={() => navigate('admin')}>For your shop</button></div><div><b>THE LITTLE DETAILS</b><button onClick={() => notify('We treat your info with care.')}>Privacy</button><button onClick={() => notify('Terms are part of this demo.')}>Terms</button><button onClick={() => navigate('signin')}>My account</button></div></div></div><div className="footer-bottom"><span>© 2026 Smart E-Commerce & Inventory Agent.</span><span>GOOD FINDS, GOOD PEOPLE <b>✳</b></span></div></footer>;

  return <div className="app-shell">{renderNav()}{page === 'shop' && shop()}{page === 'cart' && cartPage()}
    {page === 'orders' && <OrdersPage user={user} orders={orders} returns={returns} productsById={productsById} loading={ordersLoading} navigate={navigate} askInChat={askInChat} cancelOrder={cancelOrder}/>}
    {page === 'chat' && <ChatPage user={user} messages={chatMessages} sending={sending} input={chatInput} setInput={setChatInput} send={sendChat} startNewChat={startNewChat} productsById={productsById} addToCart={addToCart} navigate={navigate}/>}
    {page === 'signin' && <SignInPage user={user} onSignedIn={onSignedIn} onSignOut={() => { signOut(); navigate('shop'); }} navigate={navigate} notify={notify}/>}
    {page === 'admin' && <AdminPage user={user} productsById={productsById} navigate={navigate} notify={notify} refreshProducts={loadProducts}/>}
    {page !== 'admin' && footer()}
    {selected && <div className="modal-backdrop" onClick={() => setSelected(null)}><section className="product-modal" ref={modalRef} role="dialog" aria-modal="true" aria-labelledby="product-modal-title" onClick={e => e.stopPropagation()}><button className="modal-close icon-btn" onClick={() => setSelected(null)} aria-label="Close"><Icon name="close"/></button><ProductArt kind={selected.kind} tone={selected.tone}/><div className="modal-content"><span className="eyebrow">{selected.category} · ★ {selected.rating}</span><h2 id="product-modal-title">{selected.name}</h2><strong>{money(selected.price)}</strong><p>{selected.description}</p><div className="modal-stock"><i/> {selected.stock}</div><button className="btn dark full" disabled={selected.available <= 0} onClick={() => { addToCart(selected.id); setSelected(null); }}>{selected.available > 0 ? <>Add to bag <Icon name="bag" size={17}/></> : 'Sold out'}</button><small>Free shipping · Easy 30-day returns</small></div></section></div>}
    {toast && <div className="toast"><span>✳</span>{toast}<button onClick={() => setToast('')} aria-label="Dismiss notification"><Icon name="close" size={15}/></button></div>}
  </div>;
}

export default App;
