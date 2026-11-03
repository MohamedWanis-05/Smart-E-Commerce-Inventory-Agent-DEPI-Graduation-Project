import { useEffect, useMemo, useRef, useState } from 'react';

const initialProducts = [
  { id: 'sony', name: 'Sony WH-CH720N', category: 'Audio', price: 149.99, oldPrice: 179.99, tone: 'lavender', kind: 'headphones', label: 'BEST SELLER', rating: '4.8', stock: 'In stock', description: 'Lightweight noise cancelling headphones with rich sound and all-day comfort.' },
  { id: 'wireless', name: 'Wireless Headphones', category: 'Audio', price: 159.99, tone: 'peach', kind: 'earbuds', label: 'LOW STOCK', rating: '4.6', stock: 'Only 4 left', description: 'A compact pair with clear calls, quick pairing, and a comfortable fit.' },
  { id: 'pebble', name: 'Pebble Mini Speaker', category: 'Audio', price: 79, tone: 'pink', kind: 'speaker', label: 'JUST IN', rating: '4.9', stock: 'In stock', description: 'Big, warm sound in a little speaker made for wherever the day takes you.' },
  { id: 'runner', name: 'Everyday Run Pack', category: 'Outdoors', price: 64, tone: 'lime', kind: 'bag', label: 'COMMUNITY PICK', rating: '4.7', stock: 'In stock', description: 'A lightweight running belt with room for your phone, keys, and a little snack.' },
  { id: 'mug', name: 'Cloud Ceramic Mug', category: 'Home', price: 28, tone: 'blue', kind: 'mug', label: 'HAND FINISHED', rating: '4.9', stock: 'In stock', description: 'A handmade, soft-glazed mug for slow mornings and long conversations.' },
  { id: 'watch', name: 'Daylight Smart Watch', category: 'Tech', price: 189, tone: 'cream', kind: 'watch', label: 'STAFF FAVORITE', rating: '4.5', stock: 'In stock', description: 'Thoughtful health and activity tracking with a bright, easy-to-read display.' },
];

const initialCart = [
  { id: 'sony', quantity: 1 },
  { id: 'pebble', quantity: 1 },
];

const safeCart = (value) => Array.isArray(value) ? value.filter(item => item && typeof item.id === 'string' && Number.isInteger(item.quantity) && item.quantity > 0).map(item => ({ id: item.id, quantity: Math.min(item.quantity, 99) })) : initialCart;
const safeOrders = (value) => Array.isArray(value) ? value.filter(order => order && typeof order.id === 'string' && Number.isFinite(order.total) && Array.isArray(order.lines) && order.lines.every(line => line && typeof line.id === 'string' && Number.isInteger(line.quantity) && line.quantity > 0)).slice(0, 30) : [];

const readStore = (key, fallback) => {
  try {
    const saved = localStorage.getItem(key);
    return saved ? JSON.parse(saved) : fallback;
  } catch { return fallback; }
};

function Icon({ name, size = 20, stroke = 1.8 }) {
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

function ProductArt({ kind, tone, compact = false }) {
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

function App() {
  const [page, setPage] = useState('shop');
  const [products] = useState(initialProducts);
  const [cart, setCart] = useState(() => safeCart(readStore('smart-commerce-cart', initialCart)));
  const [orders, setOrders] = useState(() => safeOrders(readStore('smart-commerce-orders', [])));
  const [category, setCategory] = useState('All');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('featured');
  const [selected, setSelected] = useState(null);
  const [toast, setToast] = useState('');
  const [chatInput, setChatInput] = useState('');
  const [chatMessages, setChatMessages] = useState([
    { from: 'agent', text: 'Hey there! What can I help you find today?' },
    { from: 'you', text: 'I need headphones under $200 for my commute.' },
    { from: 'agent', text: 'I found a great match. The Sony WH-CH720N has lovely noise cancelling and is light enough to wear all day.' },
  ]);
  const [poStatus, setPoStatus] = useState('Awaiting approval');
  const [signedIn, setSignedIn] = useState(false);
  const [mobileMenu, setMobileMenu] = useState(false);
  const [orderFilter, setOrderFilter] = useState('All');
  const [showAllProducts, setShowAllProducts] = useState(false);
  const [scrollTarget, setScrollTarget] = useState('');
  const chatReplyTimers = useRef([]);
  const chatGeneration = useRef(0);
  const modalRef = useRef(null);
  const priorFocus = useRef(null);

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

  const cartEntries = useMemo(() => cart.map(line => ({ ...line, product: products.find(p => p.id === line.id) })).filter(line => line.product), [cart, products]);
  const count = cartEntries.reduce((sum, line) => sum + line.quantity, 0);
  const subtotal = cartEntries.reduce((sum, line) => sum + line.product.price * line.quantity, 0);
  const visibleProducts = useMemo(() => {
    const words = query.trim().toLowerCase();
    const intentRunner = /runner|running|gift/.test(words);
    const intentAudio = /noise|commute|headphone|earbud|speaker|audio/.test(words);
    const budget = words.match(/(?:under|below|less than)\s*\$?\s*(\d{2,4})/);
    let items = products.filter(p => {
      if (category !== 'All' && p.category !== category) return false;
      if (intentRunner && !(p.id === 'runner' || (words.includes('gift') && p.price < 100))) return false;
      if (intentAudio && !intentRunner && p.category !== 'Audio') return false;
      if (!intentRunner && !intentAudio && words && !`${p.name} ${p.category} ${p.description} ${p.stock}`.toLowerCase().includes(words)) return false;
      return !budget || p.price < Number(budget[1]);
    });
    if (sort === 'price-low') items = [...items].sort((a, b) => a.price - b.price);
    if (sort === 'price-high') items = [...items].sort((a, b) => b.price - a.price);
    return items;
  }, [products, category, query, sort]);

  const notify = (message) => { setToast(message); window.clearTimeout(notify.timer); notify.timer = window.setTimeout(() => setToast(''), 2600); };
  const navigate = (next) => { setPage(next); setSelected(null); setMobileMenu(false); window.scrollTo({ top: 0, behavior: 'smooth' }); };
  const persistCart = (next) => { setCart(next); try { localStorage.setItem('smart-commerce-cart', JSON.stringify(next)); } catch {} };
  const addToCart = (id, quantity = 1) => {
    const exists = cart.some(item => item.id === id);
    const next = exists ? cart.map(item => item.id === id ? { ...item, quantity: Math.min(item.quantity + quantity, 99) } : item) : [...cart, { id, quantity }];
    persistCart(next); notify('Added to your bag');
  };
  const changeQuantity = (id, delta) => persistCart(cart.map(item => item.id === id ? { ...item, quantity: item.quantity + delta } : item).filter(item => item.quantity > 0));
  const removeFromCart = (id) => { persistCart(cart.filter(item => item.id !== id)); notify('Removed from your bag'); };
  const placeOrder = () => {
    if (!cartEntries.length) return;
    const deliveryForm = document.getElementById('delivery-form');
    if (!deliveryForm?.reportValidity()) return;
    const next = [{ id: `G-${Math.floor(1000 + Math.random() * 8999)}`, date: new Date().toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }), status: 'On its way', total: subtotal, lines: cartEntries.map(line => ({ id: line.id, quantity: line.quantity })) }, ...orders];
    setOrders(next); try { localStorage.setItem('smart-commerce-orders', JSON.stringify(next)); } catch {}
    persistCart([]); navigate('orders'); notify('Order placed — your demo order is on its way!');
  };
  const startNewChat = () => {
    chatReplyTimers.current.forEach(timer => window.clearTimeout(timer));
    chatReplyTimers.current = [];
    chatGeneration.current += 1;
    setChatMessages([{ from: 'agent', text: 'Hey there! What can I help you find today?' }]);
  };
  const sendChat = (text = chatInput) => {
    if (!text.trim()) return;
    const clean = text.trim(); setChatMessages(prev => [...prev, { from: 'you', text: clean }]); setChatInput('');
    const match = /order|track/i.test(clean) ? 'Order #123 is on its way and is expected to arrive soon. You can follow the latest updates in Your orders.' : /return/i.test(clean) ? 'Of course. Most items can be returned within 30 days. I can help start a return whenever you are ready.' : /gift|runner/i.test(clean) ? 'The Everyday Run Pack is a thoughtful pick for a runner. It is light, practical, and in stock right now.' : 'I would start with the Sony WH-CH720N. It has great noise cancelling, long battery life, and comes in under your $200 budget.';
    const generation = chatGeneration.current;
    const timer = window.setTimeout(() => {
      chatReplyTimers.current = chatReplyTimers.current.filter(item => item !== timer);
      if (generation === chatGeneration.current) setChatMessages(prev => [...prev, { from: 'agent', text: match, product: /headphone|commute|under/i.test(clean) }]);
    }, 550);
    chatReplyTimers.current.push(timer);
  };

  const navLinks = [['shop', 'Shop'], ['team', 'The team'], ['orders', 'Orders'], ['returns', 'Returns']];
  const renderNav = () => <>
    <header className="topbar">
      <button className="mobile-menu-icon icon-btn" onClick={() => setMobileMenu(!mobileMenu)} aria-label="Toggle menu"><Icon name={mobileMenu ? 'close' : 'menu'} /></button>
      <button className="brand" onClick={() => navigate('shop')}><span className="brand-mark">S</span><span className="brand-name">Smart <span className="brand-dot">Commerce</span></span></button>
      <nav className={`main-nav ${mobileMenu ? 'open' : ''}`} aria-label="Main navigation">
        {navLinks.map(([key, label]) => <button key={key} className={page === key ? 'active' : ''} onClick={() => key === 'returns' ? navigate('chat') : key === 'team' ? (page === 'shop' ? document.getElementById('team')?.scrollIntoView({ behavior: 'smooth' }) : (setScrollTarget('team'), navigate('shop'))) : navigate(key)}>{label}</button>)}
      </nav>
      <div className="nav-actions">
        <button className="admin-link" onClick={() => navigate('admin')}>For your shop <span>↗</span></button>
        <button className="icon-btn account-btn" onClick={() => navigate('signin')} aria-label="Sign in"><Icon name="user" /></button>
        <button className="bag-btn" onClick={() => navigate('cart')}><Icon name="bag" size={18}/><span>Bag</span><b>{count}</b></button>
      </div>
    </header>
    <div className="mobile-nav-bar"><button onClick={() => navigate('shop')}><Icon name="box"/><span>Shop</span></button><button onClick={() => navigate('chat')}><Icon name="chat"/><span>Chat</span></button><button onClick={() => navigate('orders')}><Icon name="truck"/><span>Orders</span></button><button onClick={() => navigate('signin')}><Icon name="user"/><span>Me</span></button></div>
  </>;

  const productCard = (p, index = 0) => <article className={`product-card card-${index % 4}`} key={p.id}>
    <button className="favorite" aria-label={`Save ${p.name}`} onClick={(e) => { e.currentTarget.classList.toggle('saved'); notify('Saved to your favorites'); }}><Icon name="heart" size={19}/></button>
    <button className="product-open" onClick={() => setSelected(p)} aria-label={`View ${p.name}`}><ProductArt kind={p.kind} tone={p.tone}/></button>
    <div className="product-copy"><div className="product-kicker"><span>{p.category}</span><span className="rating">★ {p.rating}</span></div><button className="product-name" onClick={() => setSelected(p)}>{p.name}</button>
      <div className="product-bottom"><div><strong>${p.price.toFixed(2)}</strong>{p.oldPrice && <del>${p.oldPrice.toFixed(2)}</del>}</div><button className="add-btn" onClick={() => addToCart(p.id)}>Add <Icon name="plus" size={15}/></button></div>
      <p className={`stock-note ${p.stock.includes('Only') ? 'low' : ''}`}><i/> {p.stock}</p>
    </div>
  </article>;

  const shop = () => <main className="shop-page reference-shop">
    <section className="hero wrap"><div className="hero-copy"><span className="eyebrow"><i/> SMART E-COMMERCE & INVENTORY AGENT</span><h1>Shop by<br/>what you<br/><em>mean.</em></h1><p className="hero-desc">Describe the thing, not the keyword. Our agents find it, track it, return it and restock it while you browse.</p><form className="search-box" onSubmit={e => { e.preventDefault(); document.getElementById('discover')?.scrollIntoView({ behavior: 'smooth' }); }}><Icon name="search" size={20}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder="noise-cancelling headphones under $200" aria-label="Search products by meaning"/><button type="submit" aria-label="Search"><Icon name="arrow" size={20}/></button></form><div className="prompt-chips"><button className="prompt prompt-0" onClick={() => { setQuery('a gift for a runner'); document.getElementById('discover')?.scrollIntoView({ behavior: 'smooth' }); }}>a gift for a runner</button><button className="prompt prompt-1" onClick={() => { setQuery('where is order #123?'); navigate('chat'); }}>where is order #123?</button><button className="prompt prompt-2" onClick={() => { setQuery('return policy'); navigate('chat'); }}>return policy</button></div></div>
      <div className="hero-visual"><div className="orbit orbit-one"/><div className="orbit orbit-two"/><div className="float-shape shape-star">✳</div><div className="float-shape shape-burst">✦</div><div className="assistant-card"><div className="assistant-head"><span className="assistant-avatar"><Icon name="sparkle" size={18}/></span><div><b>Your shopping team</b><small><i/> Here for you, always</small></div><span className="dots">•••</span></div><div className="chat-line you-line">I need noise cancelling under $200</div><div className="chat-line agent-line"><span>Got just the thing.</span><b>Sony WH-CH720N</b><small>Lightweight, lovely sound. $149.99</small><button onClick={() => addToCart('sony')}>See the headphones <Icon name="arrow" size={14}/></button></div><div className="assistant-foot"><span className="tiny-star">✳</span> Search by meaning, not just matching words</div></div><div className="hero-sticker sticker-lime">Finder<br/>finds it <span>⌕</span></div><div className="hero-sticker sticker-peach">Helper<br/>tracks it <span>↗</span></div><div className="hero-note">Keeper keeps<br/>it in stock <span>✿</span></div></div>
    </section>
    <section className="discovery wrap" id="discover"><div className="section-heading"><div><span className="eyebrow">A LITTLE HELP, A LOT OF HEART</span><h2>Search that gets you<span className="heading-period">.</span></h2><p>Tell us what you're looking for. We'll take it from there.</p></div></div><div className="meaning-grid"><button onClick={() => { setQuery('noise cancelling under $200'); document.getElementById('shelf')?.scrollIntoView({ behavior: 'smooth' }); }}><span>01</span><div><b>Noise cancelling</b><small>Under $200</small></div><Icon name="arrow" size={16}/></button><button onClick={() => { setQuery('wireless headphones under $200'); document.getElementById('shelf')?.scrollIntoView({ behavior: 'smooth' }); }}><span>02</span><div><b>Wireless</b><small>Under $200</small></div><Icon name="arrow" size={16}/></button><button onClick={() => { setQuery('compact speaker'); document.getElementById('shelf')?.scrollIntoView({ behavior: 'smooth' }); }}><span>03</span><div><b>Compact</b><small>For little spaces</small></div><Icon name="arrow" size={16}/></button><button className="return-tile" onClick={() => navigate('chat')}><span>↩</span><div><b>Start a return</b><small>We're right here</small></div><Icon name="arrow" size={16}/></button></div></section>
    <section className="shelf-section" id="shelf"><div className="wrap"><div className="section-heading"><div><span className="eyebrow">A FEW THINGS WE LOVE</span><h2>Fresh pebbles<span className="heading-period">.</span></h2><p>Good things, in stock and ready to go.</p></div><div className="discovery-tools"><label><Icon name="search" size={17}/><input placeholder="Search the shop" value={query} onChange={e => setQuery(e.target.value)}/></label><select value={sort} onChange={e => setSort(e.target.value)} aria-label="Sort products"><option value="featured">Our picks</option><option value="price-low">Price: low to high</option><option value="price-high">Price: high to low</option></select></div></div><div className="category-tabs">{['All','Audio','Outdoors','Home','Tech'].map(item => <button key={item} className={category === item ? 'selected' : ''} onClick={() => setCategory(item)}>{item}</button>)}</div><div className="product-grid">{visibleProducts.length ? visibleProducts.slice(0, showAllProducts ? visibleProducts.length : 3).map((p,i) => productCard(p,i)) : <div className="empty-search"><span>✳</span><h3>Nothing here just yet</h3><p>Try another search, or ask your shopping team.</p><button className="btn dark" onClick={() => navigate('chat')}>Ask our assistant <Icon name="arrow" size={16}/></button></div>}</div><div className="browse-more"><span>Stock updates live</span><button onClick={() => { if (showAllProducts) { setShowAllProducts(false); } else { setCategory('All'); setQuery(''); setShowAllProducts(true); } }}>{showAllProducts ? 'Show fewer' : 'See all the good stuff'} <Icon name="arrow" size={16}/></button></div></div></section>
    <section className="why-band wrap" id="team"><div className="why-intro"><span className="eyebrow">A SMALL TEAM BEHIND EVERY CHAT</span><h2>A small team<br/>behind every chat<span>.</span></h2><p>Every message reaches the right person on the team, and every reply is checked before you see it.</p></div><div className="agent-grid"><div className="agent-tile concierge"><span className="agent-emoji">☀</span><small>LISTENS FIRST</small><h3>Concierge</h3><p>Brings in the right specialist.</p></div><div className="agent-tile finder"><span className="agent-emoji">⌕</span><small>SEARCH BY MEANING</small><h3>Finder</h3><p>Finds products by meaning.</p></div><div className="agent-tile helper"><span className="agent-emoji">↗</span><small>ORDERS, RETURNS, FAQS</small><h3>Helper</h3><p>Tracks orders and starts returns.</p></div><div className="agent-tile keeper"><span className="agent-emoji">✿</span><small>ALWAYS IN STOCK</small><h3>Keeper</h3><p>Keeps shelves stocked behind the scenes.</p></div></div></section>
  </main>;

  const cartPage = () => <main className="inner-page wrap"><div className="breadcrumbs"><button onClick={() => navigate('shop')}>Shop</button><span>/</span><span>Your bag</span></div><div className="inner-title-row"><div><span className="eyebrow">GOOD THINGS, GATHERED</span><h1>Your bag<span>.</span></h1></div><span className="item-count">{count} {count === 1 ? 'lovely thing' : 'lovely things'}</span></div>
    {!cartEntries.length ? <div className="empty-cart"><div className="empty-bag"><Icon name="bag" size={35}/><span>✳</span></div><h2>Your bag is taking a little break.</h2><p>Let's find something you'll love.</p><button className="btn dark" onClick={() => navigate('shop')}>Back to the good stuff <Icon name="arrow" size={16}/></button></div> : <div className="cart-layout"><section className="cart-list"><div className="list-header"><span>ITEM</span><span>QUANTITY</span><span>TOTAL</span></div>{cartEntries.map(({ product: p, quantity }) => <article className="cart-row" key={p.id}><button className="cart-art" onClick={() => setSelected(p)}><ProductArt kind={p.kind} tone={p.tone} compact/></button><div className="cart-info"><span className="eyebrow">{p.category}</span><button onClick={() => setSelected(p)}>{p.name}</button><span>${p.price.toFixed(2)}</span><button className="remove-btn" onClick={() => removeFromCart(p.id)}>Remove</button></div><div className="quantity-stepper"><button onClick={() => changeQuantity(p.id, -1)} aria-label="Decrease quantity"><Icon name="minus" size={15}/></button><span>{quantity}</span><button onClick={() => changeQuantity(p.id, 1)} aria-label="Increase quantity"><Icon name="plus" size={15}/></button></div><strong className="line-total">${(p.price * quantity).toFixed(2)}</strong></article>)}<div className="delivery-promise"><span><Icon name="truck" size={20}/></span><div><b>A little something on us</b><p>Your order ships free. Arrives in 3–5 business days.</p></div><Icon name="check" size={17}/></div></section>
      <aside className="order-summary"><span className="eyebrow">THE NUMBERS, NICE AND SIMPLE</span><h2>Delivery &amp; summary</h2><form id="delivery-form" className="delivery-form" onSubmit={e => e.preventDefault()}><label>Full name<input name="name" required autoComplete="name" placeholder="Your full name"/></label><label>Phone number<input name="phone" type="tel" required autoComplete="tel" placeholder="+1 (555) 000-0000"/></label><label>Street address<input name="street" required autoComplete="street-address" placeholder="Street and number"/></label><div><label>City<input name="city" required autoComplete="address-level2" placeholder="City"/></label><label>Postal code<input name="postal" required autoComplete="postal-code" placeholder="ZIP / postal"/></label></div></form><div className="summary-lines"><div><span>Subtotal</span><b>${subtotal.toFixed(2)}</b></div><div><span>Shipping</span><b className="free">On us</b></div><div><span>Taxes</span><small>Calculated at checkout</small></div></div><div className="summary-total"><span>Total</span><strong>${subtotal.toFixed(2)}</strong></div><button className="btn dark full" onClick={placeOrder}>Place your order <Icon name="arrow" size={17}/></button><p className="demo-note"><Icon name="sparkle" size={14}/> Demo checkout · no payment collected</p><div className="secure-note"><span>♡</span> Kind, secure, and always here to help.</div></aside></div>}
    <div className="cart-reassurance"><div><span>✿</span><p><b>Easy returns</b><br/>Take 30 days to decide.</p></div><div><span>☁</span><p><b>Free shipping</b><br/>A little gift, from us to you.</p></div><div><span>♥</span><p><b>Real human help</b><br/>We’re always right here.</p></div></div>
  </main>;

  const ordersPage = () => {
    const demoOrders = [
      ...orders.map(order => ({ ...order, id: order.id.replace(/^G-/, ''), lines: order.lines.map(line => ({ product: products.find(p => p.id === line.id), quantity: line.quantity })) })),
      { id: '123', date: 'Mar 18, 2026', status: 'On its way', total: 228.99, lines: [{ product: products[0], quantity: 1 }, { product: products[2], quantity: 1 }], tracking: 'Your order has shipped and is on the way.' },
      { id: '118', date: 'Mar 04, 2026', status: 'Delivered', total: 79, lines: [{ product: products[2], quantity: 1 }], tracking: 'Delivered with a little care.' },
      { id: '104', date: 'Feb 14, 2026', status: 'Return requested', total: 159.99, lines: [{ product: products[1], quantity: 1 }], tracking: 'We’re helping with your return.' },
    ];
    const filtered = demoOrders.filter(o => orderFilter === 'All' || (orderFilter === 'Active' ? o.status === 'On its way' : orderFilter === 'Delivered' ? o.status === 'Delivered' : o.status.includes('Return')));
    return <main className="inner-page wrap orders-page"><div className="breadcrumbs"><button onClick={() => navigate('shop')}>Shop</button><span>/</span><span>Your orders</span></div><div className="inner-title-row"><div><span className="eyebrow">HERE’S THE LATEST</span><h1>Your orders<span>.</span></h1></div><button className="text-link" onClick={() => navigate('chat')}>Need a hand? <Icon name="arrow" size={16}/></button></div><div className="order-tabs">{['All', 'Active', 'Delivered', 'Returns'].map(filter => <button onClick={() => setOrderFilter(filter)} className={filter === orderFilter ? 'active' : ''} key={filter}>{filter}</button>)}</div>
      <div className="orders-list">{filtered.map(order => <article className="order-card" key={order.id}><div className="order-top"><div><span className="eyebrow">ORDER #{order.id}</span><p>Placed {order.date}</p></div><span className={`status-pill ${order.status === 'Delivered' ? 'delivered' : order.status.includes('Return') ? 'returned' : ''}`}><i/>{order.status}</span></div>{order.status === 'On its way' && <div className="tracking-track"><span className="done"><i/></span><span className="done"><i/></span><span><i/></span><small>Placed</small><small>Packed</small><small>On its way</small></div>}<div className="order-products">{order.lines.filter(line => line.product).map(line => <div className="order-product" key={line.product.id}><div className="mini-art"><ProductArt kind={line.product.kind} tone={line.product.tone} compact/></div><div><b>{line.product.name}</b><small>Qty {line.quantity} · ${line.product.price.toFixed(2)}</small></div></div>)}</div><div className="order-foot"><span><small>Total</small><b>${order.total.toFixed(2)}</b></span><div><button onClick={() => { sendChat(`Where is order ${order.id}?`); navigate('chat'); }}>Ask about this order <Icon name="arrow" size={15}/></button>{order.status === 'Delivered' && <button onClick={() => { sendChat(`I would like to start a return for order ${order.id}.`); navigate('chat'); }}>Start a return <Icon name="arrow" size={15}/></button>}</div></div></article>)}</div>
    </main>;
  };

  const chatPage = () => <main className="chat-page wrap"><div className="chat-side"><span className="eyebrow">A FRIENDLY FACE, EVERY TIME</span><h1><span>Tell us the</span><em>whole thing.</em></h1><p>Our little team is here to help find your next favorite, follow a package, or sort out a return.</p><div className="chat-agent-list"><div><span className="agent-dot concierge-dot">☀</span><p><b>Concierge</b><small>Your first hello</small></p><i/></div><div><span className="agent-dot finder-dot">⌕</span><p><b>Finder</b><small>Knows the good stuff</small></p><i/></div><div><span className="agent-dot helper-dot">↗</span><p><b>Helper</b><small>Here for the details</small></p><i/></div></div><div className="human-note">✳ &nbsp; Got a tricky one? A real human will always jump in.</div></div><section className="chat-window"><header className="chat-header"><div className="chat-person"><span className="assistant-avatar"><Icon name="sparkle" size={18}/></span><div><b>Your shopping team</b><small><i/> Usually here in a few seconds</small></div></div><button className="icon-btn" onClick={startNewChat} aria-label="New conversation"><Icon name="plus"/></button></header><div className="chat-topic"><span>✳</span> A little help, right this way <small>Today · just now</small></div><div className="chat-body">{chatMessages.map((msg, i) => <div key={i} className={`message-row ${msg.from}`}><span className="message-avatar">{msg.from === 'agent' ? <Icon name="sparkle" size={15}/> : 'M'}</span><div className="message-bubble">{msg.text}{msg.product && <div className="chat-product"><div className="mini-art"><ProductArt kind="headphones" tone="lavender" compact/></div><div><b>Sony WH-CH720N</b><small>Noise cancelling · $149.99</small></div><button onClick={() => addToCart('sony')}>Add</button></div>}</div></div>)}{!chatMessages.length && <div className="chat-welcome"><span>✳</span><b>Fresh start!</b><small>What can we help with?</small></div>}</div><div className="chat-quick">{['Find a gift', 'Track my order', 'Start a return'].map(t => <button key={t} onClick={() => sendChat(t)}>{t} <Icon name="arrow" size={13}/></button>)}</div><form className="chat-composer" onSubmit={e => { e.preventDefault(); sendChat(); }}><input value={chatInput} onChange={e => setChatInput(e.target.value)} placeholder="Tell us what's on your mind…" aria-label="Message your shopping team"/><button disabled={!chatInput.trim()} aria-label="Send message"><Icon name="arrow" size={19}/></button></form><p className="chat-disclaimer">Your shopping team is a demo experience.</p></section></main>;

  const signInPage = () => <main className="signin-page wrap"><div className="signin-art"><div className="signin-art-circle"><span>✿</span><div className="signin-product">☕</div><div className="signin-asterisk">✳</div></div><div className="signin-quote">“The best finds feel<br/>like they were waiting<br/>for you.” <span>— your shopping team</span></div><div className="sign-decoration deco-one">✦</div><div className="sign-decoration deco-two">♥</div></div><section className="signin-card"><span className="eyebrow">YOUR LITTLE CORNER OF THE INTERNET</span><h1>Welcome<br/>back<span>.</span></h1><p>Sign in to pick up right where you left off.</p><form onSubmit={e => { e.preventDefault(); setSignedIn(true); notify('Welcome back — this is a demo sign-in.'); navigate('orders'); }}><label>Email address<input type="email" required placeholder="you@example.com" autoComplete="email"/></label><label>Password<div className="password-wrap"><input type="password" required minLength="4" placeholder="Your password" autoComplete="current-password"/><button type="button" onClick={() => notify('Password reset is part of the demo experience.')}>Forgot?</button></div></label><button className="btn dark full">Sign in <Icon name="arrow" size={16}/></button></form><div className="or-line"><span/> or <span/></div><button className="btn outline full" onClick={() => { setSignedIn(true); notify('Welcome! Demo account created.'); navigate('shop'); }}>Create a demo account <Icon name="arrow" size={16}/></button><p className="demo-signin-note"><Icon name="sparkle" size={15}/> Demo sign-in only. Your details stay on this device.</p></section></main>;

  const adminPage = () => <main className="admin-page wrap"><div className="admin-heading"><div><span className="eyebrow">YOUR SHOP, WORKING QUIETLY</span><h1>Good morning<span>.</span></h1><p>Here’s what your little shop has been up to.</p></div><button className="btn dark" onClick={() => notify('Stock check complete — everything looks good!')}>Run stock check <Icon name="sparkle" size={16}/></button></div><div className="admin-metrics"><div><span className="metric-icon lavender-bg"><Icon name="box"/></span><small>IN YOUR SHOP</small><strong>248</strong><span>products</span><em>↗ &nbsp;12 this month</em></div><div><span className="metric-icon lime-bg"><Icon name="bag"/></span><small>ON THE MOVE</small><strong>36</strong><span>orders today</span><em>↗ &nbsp;8.2% this week</em></div><div><span className="metric-icon pink-bg"><Icon name="sparkle"/></span><small>NEEDS A LOOK</small><strong>3</strong><span>stock alerts</span><em className="attention">A quick check-in</em></div><div><span className="metric-icon peach-bg"><Icon name="chat"/></span><small>HAPPY HELPERS</small><strong>97<span className="percent">%</span></strong><span>helpful replies</span><em>↗ &nbsp;Rated by your customers</em></div></div><div className="admin-content"><section className="po-card"><div className="po-title"><div><span className="eyebrow">A LITTLE NUDGE FROM KEEPER</span><h2>Ready for your okay?</h2></div><span className={`status-pill ${poStatus === 'Approved' ? 'delivered' : ''}`}><i/>{poStatus}</span></div><div className="po-summary"><div className="po-number">✳ <span>PO #1048</span><small>Suggested automatically</small></div><p>Looks like these bestsellers are almost out. Keeper put together a restock plan so you don’t have to.</p></div><div className="po-table"><div className="po-table-head"><span>PRODUCT</span><span>ON HAND</span><span>REORDER</span><span>UNIT PRICE</span></div>{[{p:products[1], hand:4, qty:40},{p:products[2], hand:7, qty:30}].map(row => <div className="po-row" key={row.p.id}><span><div className="po-art"><ProductArt kind={row.p.kind} tone={row.p.tone} compact/></div><b>{row.p.name}</b></span><span className="warning-text">{row.hand} left</span><span>× {row.qty}</span><span>${row.p.price.toFixed(2)}</span></div>)}</div><div className="po-total"><span>Total amount</span><b>{(products[1].price * 40 + products[2].price * 30).toLocaleString('en-US', { style: 'currency', currency: 'USD' })}</b></div><p className="po-explain"><span>✳</span> Stock is low, so Keeper suggested a top-up based on how quickly these have been moving.</p><div className="po-actions">{poStatus === 'Awaiting approval' ? <><button className="btn dark" onClick={() => { setPoStatus('Approved'); notify('Purchase order approved in this demo.'); }}>Looks good, approve <Icon name="check" size={16}/></button><button className="btn outline" onClick={() => { setPoStatus('Needs a second look'); notify('Purchase order sent back for review.'); }}>Let me review it</button></> : <span className="po-result"><Icon name="check" size={17}/>{poStatus === 'Approved' ? 'Purchase order approved' : 'Sent back for review'}</span>}</div></section><aside className="activity-card"><div className="activity-title"><div><span className="eyebrow">THE QUIETLY GOOD WORK</span><h2>Keeper’s notes</h2></div><button className="icon-btn" onClick={() => notify('You’re all caught up!')} aria-label="More activity">•••</button></div><div className="activity-feed"><div><span className="feed-dot orange"/><p><b>Stock check complete</b><small>A few things need a top-up.</small><em>Just now</em></p></div><div><span className="feed-dot lime-dot"/><p><b>PO #1048 is ready</b><small>2 products · waiting for your okay</small><em>8 minutes ago</em></p></div><div><span className="feed-dot pink-dot"/><p><b>28 lovely orders sent out</b><small>Everyone’s package is on its way.</small><em>Today, 10:42 am</em></p></div><div><span className="feed-dot purple-dot"/><p><b>Helped a customer find a gift</b><small>They found just the right thing.</small><em>Today, 9:16 am</em></p></div></div><button className="activity-link" onClick={() => notify('You’re caught up on all activity.')}>See all activity <Icon name="arrow" size={15}/></button></aside></div><div className="admin-footer"><span>✳ &nbsp; Your shop’s little helper is on the job.</span><button onClick={() => navigate('shop')}>Visit your storefront <Icon name="arrow" size={14}/></button></div></main>;

  const footer = () => <footer className="footer wrap"><div className="footer-top"><div><button className="brand footer-brand" onClick={() => navigate('shop')}><span className="brand-mark">S</span><span className="brand-name">Smart Commerce<span className="brand-dot">.</span></span></button><p>Find your next favorite.<br/>We'll take it from here.</p></div><div className="footer-links"><div><b>THE GOOD STUFF</b><button onClick={() => navigate('shop')}>Shop</button><button onClick={() => navigate('chat')}>Ask your team</button><button onClick={() => navigate('orders')}>Your orders</button></div><div><b>HERE TO HELP</b><button onClick={() => navigate('chat')}>Returns & exchanges</button><button onClick={() => navigate('chat')}>Get in touch</button><button onClick={() => navigate('admin')}>For your shop</button></div><div><b>THE LITTLE DETAILS</b><button onClick={() => notify('We treat your info with care.')}>Privacy</button><button onClick={() => notify('Terms are part of this demo.')}>Terms</button><button onClick={() => navigate('signin')}>My account</button></div></div></div><div className="footer-bottom"><span>© 2026 Smart E-Commerce & Inventory Agent.</span><span>GOOD FINDS, GOOD PEOPLE <b>✳</b></span></div></footer>;

  return <div className="app-shell">{renderNav()}{page === 'shop' && shop()}{page === 'cart' && cartPage()}{page === 'orders' && ordersPage()}{page === 'chat' && chatPage()}{page === 'signin' && signInPage()}{page === 'admin' && adminPage()}{page !== 'admin' && footer()}
    {selected && <div className="modal-backdrop" onClick={() => setSelected(null)}><section className="product-modal" ref={modalRef} role="dialog" aria-modal="true" aria-labelledby="product-modal-title" onClick={e => e.stopPropagation()}><button className="modal-close icon-btn" onClick={() => setSelected(null)} aria-label="Close"><Icon name="close"/></button><ProductArt kind={selected.kind} tone={selected.tone}/><div className="modal-content"><span className="eyebrow">{selected.category} · ★ {selected.rating}</span><h2 id="product-modal-title">{selected.name}</h2><strong>${selected.price.toFixed(2)}</strong><p>{selected.description}</p><div className="modal-stock"><i/> {selected.stock}</div><button className="btn dark full" onClick={() => { addToCart(selected.id); setSelected(null); }}>Add to bag <Icon name="bag" size={17}/></button><small>Free shipping · Easy 30-day returns</small></div></section></div>}
    {toast && <div className="toast"><span>✳</span>{toast}<button onClick={() => setToast('')} aria-label="Dismiss notification"><Icon name="close" size={15}/></button></div>}
  </div>;
}

export default App;
