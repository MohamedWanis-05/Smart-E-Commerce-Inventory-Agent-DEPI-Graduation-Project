import { useState } from 'react';

import { api } from '../api.js';
import { Icon } from '../ui.jsx';

// Sign in, create an account, or (when signed in) see the account and sign out.
export default function SignInPage({ user, onSignedIn, onSignOut, navigate, notify }) {
  const [mode, setMode] = useState('signin');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const email = String(form.get('email') || '').trim();
    const password = String(form.get('password') || '');
    setBusy(true);
    setError('');
    try {
      const result = mode === 'signin'
        ? await api.login(email, password)
        : await api.register(email, password, String(form.get('name') || '').trim());
      await onSignedIn(result);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const art = <div className="signin-art"><div className="signin-art-circle"><span>✿</span><div className="signin-product">☕</div><div className="signin-asterisk">✳</div></div><div className="signin-quote">“The best finds feel<br/>like they were waiting<br/>for you.” <span>— your shopping team</span></div><div className="sign-decoration deco-one">✦</div><div className="sign-decoration deco-two">♥</div></div>;

  if (user) {
    return <main className="signin-page wrap">{art}<section className="signin-card">
      <span className="eyebrow">YOUR LITTLE CORNER OF THE INTERNET</span>
      <h1>Hi, {user.full_name.split(' ')[0]}<span>.</span></h1>
      <p>Signed in as <b>{user.email}</b>{user.role === 'admin' && ' · store admin'}.</p>
      <button className="btn dark full" onClick={() => navigate('orders')}>Your orders <Icon name="arrow" size={16}/></button>
      {user.role === 'admin' && <button className="btn outline full account-gap" onClick={() => navigate('admin')}>Open the shop dashboard <Icon name="arrow" size={16}/></button>}
      <div className="or-line"><span/> or <span/></div>
      <button className="btn outline full" onClick={() => { onSignOut(); notify('Signed out. See you soon!'); }}>Sign out</button>
    </section></main>;
  }

  const registering = mode === 'register';
  return <main className="signin-page wrap">{art}<section className="signin-card">
    <span className="eyebrow">YOUR LITTLE CORNER OF THE INTERNET</span>
    <h1>{registering ? <>Nice to<br/>meet you</> : <>Welcome<br/>back</>}<span>.</span></h1>
    <p>{registering ? 'Create an account to order, track and return.' : 'Sign in to pick up right where you left off.'}</p>
    <form onSubmit={submit} key={mode}>
      {registering && <label>Full name<input name="name" required maxLength={150} placeholder="Your full name" autoComplete="name"/></label>}
      <label>Email address<input name="email" type="email" required placeholder="you@example.com" autoComplete="email"/></label>
      <label>Password<div className="password-wrap"><input name="password" type="password" required minLength={registering ? 8 : 1} placeholder={registering ? 'At least 8 characters' : 'Your password'} autoComplete={registering ? 'new-password' : 'current-password'}/>{!registering && <button type="button" onClick={() => notify('Email support@souq.local to reset your password.')}>Forgot?</button>}</div></label>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="btn dark full" disabled={busy}>{busy ? 'One moment…' : registering ? 'Create account' : 'Sign in'} <Icon name="arrow" size={16}/></button>
    </form>
    <div className="or-line"><span/> or <span/></div>
    <button className="btn outline full" onClick={() => { setMode(registering ? 'signin' : 'register'); setError(''); }}>{registering ? 'I already have an account' : 'Create an account'} <Icon name="arrow" size={16}/></button>
    <p className="demo-signin-note"><Icon name="sparkle" size={15}/> Demo accounts: customer@souq.local / customer12345 · admin@souq.local / admin12345</p>
  </section></main>;
}
