import { createContext, useContext, useState, useEffect, ReactNode } from 'react';
import api, { loginUser } from '@/lib/api';

export interface User {
    id: number;
    email: string;
    name: string | null;
    phone_number?: string | null;
    tenant_id: number | null;
    role_id: number | null;
    role_name?: string | null;
    role?: { name: string } | null;
    created_at: string;
    /** The workspace currency every amount without a code of its own is shown in. */
    workspace_currency?: string | null;
}

interface AuthContextType {
    user: User | null;
    token: string | null;
    isAuthenticated: boolean;
    isLoading: boolean;
    login: (email: string, password: string) => Promise<void>;
    register: (name: string, email: string, password: string) => Promise<void>;
    logout: () => void;
    updateUser: (updatedUser: User) => void;
    refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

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

    const login = async (email: string, password: string) => {
        const { access_token } = await loginUser(email, password);
        localStorage.setItem('token', access_token);
        setToken(access_token);

        const response = await api.get('/auth/users/me');
        setUser(parseUser(response.data));
    };

    const register = async (name: string, email: string, password: string) => {
        await api.post('/auth/register', { name, email, password });

        const { access_token } = await loginUser(email, password);
        localStorage.setItem('token', access_token);
        setToken(access_token);

        const response = await api.get('/auth/users/me');
        setUser(parseUser(response.data));
    };

    const logout = () => {
        localStorage.removeItem('token');
        setUser(null);
        setToken(null);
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
        <AuthContext.Provider value={{ user, token, isAuthenticated, isLoading, login, register, logout, updateUser, refreshUser }}>
            {children}
        </AuthContext.Provider>
    );
}

export function useAuth() {
    const context = useContext(AuthContext);
    if (context === undefined) {
        throw new Error('useAuth must be used within an AuthProvider');
    }
    return context;
}
