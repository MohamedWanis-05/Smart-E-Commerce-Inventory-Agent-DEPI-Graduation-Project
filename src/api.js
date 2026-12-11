// api.js — the only place the storefront talks to the backend.
// Every call goes to /api/v1 (Vite proxies /api to the FastAPI server on port 8000).

const BASE = '/api/v1';
const TOKEN_KEY = 'souq-token';

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export const getToken = () => {
  try { return localStorage.getItem(TOKEN_KEY); } catch { return null; }
};

export const setToken = (token) => {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch { /* private mode: the session lasts until reload */ }
};

// FastAPI errors are {"detail": "..."} or, for validation, {"detail": [{msg, loc}, ...]}.
const errorMessage = (body, status) => {
  const detail = body?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    const first = detail[0];
    const field = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : '';
    return field ? `${field}: ${first.msg}` : first.msg;
  }
  if (status === 0) return 'Cannot reach the server. Is the API running?';
  return `Request failed (${status})`;
};

export async function request(path, { method = 'GET', body, signal, auth = true } = {}) {
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const token = auth ? getToken() : null;
  if (token) headers.Authorization = `Bearer ${token}`;

  let response;
  try {
    response = await fetch(BASE + path, {
      method, headers, signal, body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError(0, errorMessage(null, 0));
  }
  if (response.status === 204) return null;
  let data = null;
  try { data = await response.json(); } catch { /* empty or non-JSON body */ }
  if (!response.ok) throw new ApiError(response.status, errorMessage(data, response.status));
  return data;
}

export const api = {
  // auth
  login: (email, password) => request('/auth/login', { method: 'POST', body: { email, password }, auth: false }),
  register: (email, password, full_name) => request('/auth/register', { method: 'POST', body: { email, password, full_name }, auth: false }),
  me: () => request('/auth/me'),

  // catalog
  products: () => request('/products?limit=100', { auth: false }),

  // cart and orders
  cart: () => request('/cart'),
  addToCart: (product_id, quantity = 1) => request('/cart/items', { method: 'POST', body: { product_id, quantity } }),
  updateCartItem: (itemId, quantity) => request(`/cart/items/${itemId}`, { method: 'PATCH', body: { quantity } }),
  removeCartItem: (itemId) => request(`/cart/items/${itemId}`, { method: 'DELETE' }),
  placeOrder: (shipping_address) => request('/orders', { method: 'POST', body: { shipping_address } }),
  orders: () => request('/orders'),
  cancelOrder: (id) => request(`/orders/${id}/cancel`, { method: 'POST' }),
  returns: () => request('/returns'),
  requestReturn: (order_id, reason) => request('/returns', { method: 'POST', body: { order_id, reason } }),

  // chat (Supervisor)
  chat: (message, session_id, signal) => request('/chat', { method: 'POST', body: { message, session_id }, signal }),
  chatMessages: (sessionId) => request(`/chat/sessions/${sessionId}/messages`),

  // admin
  inventory: () => request('/inventory'),
  alerts: () => request('/inventory/alerts'),
  purchaseOrders: (status) => request(`/purchase-orders${status ? `?status=${status}` : ''}`),
  poAction: (id, action, body) => request(`/purchase-orders/${id}/${action}`, { method: 'POST', body }),
  reviewStatus: () => request('/inventory/review'),
  startReview: () => request('/inventory/review', { method: 'POST' }),
  adminOrders: () => request('/admin/orders'),
  setOrderStatus: (id, status) => request(`/admin/orders/${id}/status`, { method: 'PATCH', body: { status } }),
  adminReturns: () => request('/admin/returns'),
  setReturnStatus: (id, status) => request(`/admin/returns/${id}`, { method: 'PATCH', body: { status } }),
};
