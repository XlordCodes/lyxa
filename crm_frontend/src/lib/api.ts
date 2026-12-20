import axios from 'axios';
import { notifySessionExpired } from './session';

// Every request gets a deadline. Without one a slow server leaves the screen on
// a skeleton forever, which reads as "still loading" when the truth is "never
// going to answer". 20 seconds is long enough for a normal page and short enough
// that nobody sits on a spinner wondering.
export const REQUEST_TIMEOUT_MS = 20000;

// The one place the API's address is decided. A production build sets
// VITE_API_URL; the localhost value is only what a development build falls back
// to. Nothing here reads the incoming request's host, so a form address shown to
// a shop is the address the whole app talks to and not whatever a proxy passed
// through.
export const API_BASE: string = import.meta.env.VITE_API_URL || 'http://localhost:8000/v1/api';

const api = axios.create({
    baseURL: API_BASE,
    headers: {
        'Content-Type': 'application/json',
    },
    timeout: REQUEST_TIMEOUT_MS,
});

// Request interceptor to add token if it exists
api.interceptors.request.use(
    (config) => {
        const token = localStorage.getItem('token');
        if (token && config.headers) {
            config.headers.Authorization = `Bearer ${token}`;
        }
        return config;
    },
    (error) => {
        return Promise.reject(error);
    }
);

// A 401 mid-session is not a dead end. The session gate asks for the password
// again over the screen that still holds the work, instead of navigating to
// /login and taking the form with it. The login request itself is exempt, or a
// wrong password would open a second dialog about the wrong thing.
api.interceptors.response.use(
    (response) => response,
    (error) => {
        const status = error?.response?.status;
        const url: string = error?.config?.url ?? '';
        if (status === 401 && !url.includes('/auth/token')) {
            notifySessionExpired();
        }
        return Promise.reject(error);
    }
);

export const loginUser = async (email: string, password: string) => {
    const params = new URLSearchParams();
    // OAuth2 specification requires explicitly stating the grant_type
    params.append('grant_type', 'password');
    // Backend uses OAuth2PasswordRequestForm which strictly requires 'username'
    params.append('username', email);
    params.append('password', password);

    const response = await api.post('/auth/token', params, {
        headers: {
            'Content-Type': 'application/x-www-form-urlencoded',
        },
    });
    return response.data;
};

/**
 * The second half of signing in: the challenge the password step handed back,
 * plus a code from the person's app or one of their recovery codes. Public
 * route, so no bearer token is involved - the challenge token in the body is
 * the whole authorisation, and it only lasts five minutes.
 */
export const verifyMfa = async (
    challengeToken: string,
    answer: { code?: string; recovery_code?: string },
) => {
    const response = await api.post('/auth/mfa/verify', {
        challenge_token: challengeToken,
        ...answer,
    });
    return response.data;
};

export default api;