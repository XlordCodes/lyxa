import { createContext } from 'react';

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
    /** False until the address is confirmed; the shell shows a banner. */
    email_verified?: boolean;
}

interface AuthContextType {
    user: User | null;
    token: string | null;
    isAuthenticated: boolean;
    isLoading: boolean;
    login: (email: string, password: string) => Promise<void>;
    register: (
        name: string,
        email: string,
        password: string,
        accepted: { terms: string; privacy: string },
    ) => Promise<void>;
    /** Ends the session on the server as well as on screen. */
    logout: () => Promise<void>;
    updateUser: (updatedUser: User) => void;
    refreshUser: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined);
