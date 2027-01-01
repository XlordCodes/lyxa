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
    /** Whether the round robin covers this person. An admin decides. */
    in_lead_pool?: boolean;
    /** "available" or "away": whether they can take a lead right now. */
    assignment_status?: string;
}

/** What the password step came back with: a session, or a request for the second factor. */
export interface LoginOutcome {
    mfaRequired: boolean;
    challengeToken?: string;
}

interface AuthContextType {
    user: User | null;
    token: string | null;
    isAuthenticated: boolean;
    isLoading: boolean;
    login: (email: string, password: string) => Promise<LoginOutcome>;
    register: (
        name: string,
        email: string,
        password: string,
        accepted: { terms: string; privacy: string },
        captcha: { id: string; answer: string },
    ) => Promise<void>;
    /** Ends the session on the server as well as on screen. */
    logout: () => Promise<void>;
    /** Finish a sign-in the password step paused for a code. */
    loginWithSecondFactor: (
        challengeToken: string,
        answer: { code?: string; recovery_code?: string },
    ) => Promise<void>;
    updateUser: (updatedUser: User) => void;
    refreshUser: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextType | undefined>(undefined);
