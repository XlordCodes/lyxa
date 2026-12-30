import { useState, useEffect, ReactNode } from 'react';
import { AuthContext } from './auth-context';
import type { LoginOutcome, User } from './auth-context';
import api, { loginUser, verifyMfa } from '@/lib/api';

type RawUser = Partial<User> & {
    role_name?: string | null;
    role?: { name?: string } | string | null;
};

const parseUser = (data: unknown): User => {
    const raw = data as RawUser;

    // Explicitly extract role_name with full fallback chain.
    // Guarantees role_name is never lost during deserialization.
    let role_name: string | null = null;

    if (raw.role_name) {
        role_name = raw.role_name;
    } else if (raw.role && typeof raw.role === "object" && raw.role.name) {
        role_name = raw.role.name;
    } else if (typeof raw.role === "string") {
        role_name = raw.role;
    }

    return {
        ...raw,
        role_name,
        role: typeof raw.role === "object" ? raw.role : null,
    } as User;
};

export function AuthProvider({ children }: { children: ReactNode }) {
    const [user, setUser] = useState<User | null>(null);
    const [token, setToken] = useState<string | null>(() => localStorage.getItem('token'));
    const [isLoading, setIsLoading] = useState(true);

    useEffect(() => {
        const checkAuth = async () => {
            const storedToken = localStorage.getItem('token');
            if (storedToken) {
                try {
                    const response = await api.get('/auth/users/me');
                    setUser(parseUser(response.data));
                    setToken(storedToken);
                } catch {
                    localStorage.removeItem('token');
                    setUser(null);
                    setToken(null);
                }
            }
            setIsLoading(false);
        };
        checkAuth();
    }, []);

    // A password is not always the whole sign-in. When the account has a second
    // factor the server answers with a challenge instead of a token, and this
    // returns that instead of pretending the person is in.
    const login = async (email: string, password: string): Promise<LoginOutcome> => {
        const answer = await loginUser(email, password);

        if (answer?.mfa_required) {
            return { mfaRequired: true, challengeToken: answer.challenge_token as string };
        }

        localStorage.setItem('token', answer.access_token);
        setToken(answer.access_token);

        const response = await api.get('/auth/users/me');
        setUser(parseUser(response.data));
        return { mfaRequired: false };
    };

    const loginWithSecondFactor = async (
        challengeToken: string,
        answer: { code?: string; recovery_code?: string },
    ) => {
        const { access_token } = await verifyMfa(challengeToken, answer);
        localStorage.setItem('token', access_token);
        setToken(access_token);

        const response = await api.get('/auth/users/me');
        setUser(parseUser(response.data));
    };

    const register = async (
        name: string,
        email: string,
        password: string,
        accepted: { terms: string; privacy: string },
        captcha: { id: string; answer: string },
    ) => {
        // The versions the person actually saw. The server refuses a signup
        // whose versions are not the ones it publishes, so sending what the page
        // showed is the only way through.
        await api.post('/auth/register', {
            name,
            email,
            password,
            accepted_terms_version: accepted.terms,
            accepted_privacy_version: accepted.privacy,
            // The challenge the page showed and the answer typed into it. The
            // server refuses a signup without one, so it travels with the form.
            captcha_id: captcha.id,
            captcha_answer: captcha.answer,
        });

        const { access_token } = await loginUser(email, password);
        localStorage.setItem('token', access_token);
        setToken(access_token);

        const response = await api.get('/auth/users/me');
        setUser(parseUser(response.data));
    };

    /**
     * End the session on the server, then forget it here.
     *
     * Clearing storage alone left the token valid for its full thirty minutes:
     * anybody holding a copy - a shared machine, a support screenshot, a browser
     * sync - could keep using it after the person had "logged out". The route
     * bumps the account's token version, which is what makes every token minted
     * before it stale.
     *
     * The screen is cleared whatever the server says. A failed logout must not
     * leave somebody staring at a session they asked to end, and the token is
     * useless to this browser either way; the next request will 401 if the
     * server never heard us.
     */
    const logout = async () => {
        try {
            await api.post('/auth/logout');
        } catch {
            // Deliberately swallowed: see above.
        } finally {
            localStorage.removeItem('token');
            setUser(null);
            setToken(null);
        }
    };

    const updateUser = (updatedUser: User) => {
        setUser(parseUser(updatedUser));
    };

    // Re-read the profile after something that changes it, such as the
    // workspace currency, so every screen formatting money picks up the new
    // value without a reload.
    const refreshUser = async () => {
        try {
            const response = await api.get('/auth/users/me');
            setUser(parseUser(response.data));
        } catch {
            // Leave the last known profile in place; the caller surfaces the error.
        }
    };

    const isAuthenticated = !!user && !!token;

    return (
        <AuthContext.Provider value={{ user, token, isAuthenticated, isLoading, login, loginWithSecondFactor, register, logout, updateUser, refreshUser }}>
            {children}
        </AuthContext.Provider>
    );
}

export type { User };
