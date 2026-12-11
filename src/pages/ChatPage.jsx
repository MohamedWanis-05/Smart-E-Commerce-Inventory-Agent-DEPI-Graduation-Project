import { useEffect, useRef } from 'react';

import { AGENT_NAMES, Icon, ORDER_STATUS, ProductArt, money } from '../ui.jsx';

const GREETING = { from: 'agent', agent: 'supervisor', text: 'Hey there! I can help you find products, track an order, start a return or answer questions about shipping and warranty.' };

// One conversation with the Supervisor (POST /api/v1/chat). State lives in App
// so a message sent from the Orders page shows up here.
export default function ChatPage({ user, messages, sending, input, setInput, send, startNewChat, productsById, addToCart, navigate }) {
  const bodyRef = useRef(null);
  useEffect(() => {
    bodyRef.current?.scrollTo({ top: bodyRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, sending]);

  const shown = [GREETING, ...messages];
  const quick = user
    ? ['Where is my last order?', 'Headphones under $150', 'What is your return policy?']
    : ['Find a gift', 'Headphones under $150', 'How long does shipping take?'];

  return <main className="chat-page wrap"><div className="chat-side"><span className="eyebrow">A FRIENDLY FACE, EVERY TIME</span><h1><span>Tell us the</span><em>whole thing.</em></h1><p>Our little team is here to help find your next favorite, follow a package, or sort out a return.</p><div className="chat-agent-list"><div><span className="agent-dot concierge-dot">☀</span><p><b>Concierge</b><small>Routes your message</small></p><i/></div><div><span className="agent-dot finder-dot">⌕</span><p><b>Finder</b><small>Finds products by meaning</small></p><i/></div><div><span className="agent-dot helper-dot">↗</span><p><b>Helper</b><small>Orders, returns and policies</small></p><i/></div></div>
    {!user && <div className="human-note">✳ &nbsp; <button className="inline-link" onClick={() => navigate('signin')}>Sign in</button> so Helper can look up your orders.</div>}
    {user && <div className="human-note">✳ &nbsp; Signed in as {user.full_name}. Helper can see your orders.</div>}
  </div>
  <section className="chat-window"><header className="chat-header"><div className="chat-person"><span className="assistant-avatar"><Icon name="sparkle" size={18}/></span><div><b>Your shopping team</b><small><i/> Usually here in a few seconds</small></div></div><button className="icon-btn" onClick={startNewChat} aria-label="New conversation"><Icon name="plus"/></button></header>
    <div className="chat-topic"><span>✳</span> A little help, right this way <small>Today · just now</small></div>
    <div className="chat-body" ref={bodyRef} aria-live="polite">{shown.map((msg, i) => <div key={i} className={`message-row ${msg.from}`}>
      <span className="message-avatar">{msg.from === 'agent' ? <Icon name="sparkle" size={15}/> : (user?.full_name?.[0] || 'Y')}</span>
      <div className="message-bubble">
        {msg.from === 'agent' && msg.agent && <span className="message-agent">{AGENT_NAMES[msg.agent] || 'Concierge'}</span>}
        <span className="message-text">{msg.text}</span>
        {msg.products?.map(item => {
          const product = productsById[item.id];
          return <div className="chat-product" key={item.id}>
            {product && <div className="mini-art"><ProductArt kind={product.kind} tone={product.tone} compact/></div>}
            <div><b>{item.name || product?.name}</b><small>{money(item.price ?? product?.price ?? 0, item.currency || 'USD')}</small>{item.reason && <small className="chat-reason">{item.reason}</small>}</div>
            {product && product.available > 0 && <button onClick={() => addToCart(product.id)}>Add</button>}
          </div>;
        })}
        {msg.orders?.slice(0, 3).map(order => <button className="chat-order" key={order.id} onClick={() => navigate('orders')}>
          <b>Order #{order.id}</b><small>{ORDER_STATUS[order.status] || order.status}{order.items ? ` · ${order.items.map(i => i.name).join(', ')}` : ''}</small>
        </button>)}
        {msg.returns?.map(ret => <div className="chat-order" key={ret.id}><b>Return #{ret.id}</b><small>Order #{ret.order_id} · {ret.status}</small></div>)}
        {msg.sources?.length > 0 && <small className="chat-sources">From our policies: {msg.sources.map(s => s.title).join(' · ')}</small>}
      </div></div>)}
      {sending && <div className="message-row agent"><span className="message-avatar"><Icon name="sparkle" size={15}/></span><div className="message-bubble typing"><i/><i/><i/></div></div>}
    </div>
    <div className="chat-quick">{quick.map(t => <button key={t} disabled={sending} onClick={() => send(t)}>{t} <Icon name="arrow" size={13}/></button>)}</div>
    <form className="chat-composer" onSubmit={e => { e.preventDefault(); send(); }}><input maxLength={2000} value={input} onChange={e => setInput(e.target.value)} placeholder="Tell us what's on your mind…" aria-label="Message your shopping team"/><button disabled={sending || !input.trim()} aria-label="Send message"><Icon name="arrow" size={19}/></button></form>
    <p className="chat-disclaimer">{sending ? 'Your team is on it…' : 'Ask about products, orders, returns, shipping or warranty.'}</p>
  </section></main>;
}
