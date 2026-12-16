import { errorMessage } from '@/lib/pagination'
import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { Compass } from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { toast } from 'sonner';

import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

export default function Login() {
    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    // A failed sign-in used to be a toast and nothing else: gone in a few
    // seconds, not attached to the fields, and unreadable to a screen reader
    // once it had passed. This holds it on the form instead.
    const [error, setError] = useState<string | null>(null);

    // The password step can pause the sign-in: the account has a second factor,
    // and the server answered with a five-minute challenge instead of a token.
    // This holds that challenge while the person types the code from their app.
    const [challenge, setChallenge] = useState<string | null>(null);
    const [code, setCode] = useState('');
    const [useRecovery, setUseRecovery] = useState(false);
    const [recoveryCode, setRecoveryCode] = useState('');

    const { login, loginWithSecondFactor } = useAuth();
    const navigate = useNavigate();

    const handleLogin = async (e: React.FormEvent) => {
        e.preventDefault();
        setIsLoading(true);
        setError(null);

        try {
            const outcome = await login(email, password);
            if (outcome.mfaRequired && outcome.challengeToken) {
                setChallenge(outcome.challengeToken);
                return;
            }
            navigate('/', { replace: true });
        } catch (err: unknown) {
            const message = errorMessage(err) || 'Invalid email or password';
            setError(message);
            toast.error(message);
        } finally {
            setIsLoading(false);
        }
    };

    const handleSecondFactor = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!challenge) return;
        setIsLoading(true);
        setError(null);

        try {
            await loginWithSecondFactor(
                challenge,
                useRecovery ? { recovery_code: recoveryCode.trim() } : { code: code.trim() },
            );
            navigate('/', { replace: true });
        } catch (err: unknown) {
            const message =
                errorMessage(err) || 'That code was not accepted. Try the current one from your app.';
            setError(message);
        } finally {
            setIsLoading(false);
        }
    };

    const backToPassword = () => {
        setChallenge(null);
        setCode('');
        setRecoveryCode('');
        setUseRecovery(false);
        setError(null);
    };

    return (
        <div className="flex min-h-screen w-full items-center justify-center bg-[#FAFAFA] px-4">
            <Card className="w-full max-w-sm border-none shadow-e1 bg-panel rounded-md overflow-hidden">
                <CardHeader className="space-y-3 pb-6 text-center">
                    <div className="flex justify-center mb-2">
                        <div className="h-12 w-12 bg-panel-alt rounded-md flex items-center justify-center">
                            <Compass className="w-6 h-6 text-ink" strokeWidth={1.5} />
                        </div>
                    </div>
                    <CardTitle as="h1" className="text-xl font-medium text-ink tracking-tight">
                        Northstar CRM
                    </CardTitle>
                    <CardDescription className="text-ink-3 text-sm">
                        Welcome back. Please sign in to continue.
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    {challenge ? (
                        <form onSubmit={handleSecondFactor} className="space-y-4">
                            <p className="text-sm text-ink-3">
                                Enter the {useRecovery ? 'recovery code' : 'six-digit code'} from your
                                authenticator app to finish signing in.
                            </p>

                            {useRecovery ? (
                                <div className="space-y-2">
                                    <Label htmlFor="recovery_code" className="text-ink-2 text-sm font-medium">
                                        Recovery code
                                    </Label>
                                    <Input
                                        id="recovery_code"
                                        autoComplete="one-time-code"
                                        value={recoveryCode}
                                        onChange={(e) => setRecoveryCode(e.target.value)}
                                        required
                                        autoFocus
                                        aria-invalid={error ? true : undefined}
                                        aria-describedby={error ? 'login-error' : undefined}
                                        className="h-9 font-mono"
                                    />
                                </div>
                            ) : (
                                <div className="space-y-2">
                                    <Label htmlFor="mfa_code" className="text-ink-2 text-sm font-medium">
                                        Six-digit code
                                    </Label>
                                    <Input
                                        id="mfa_code"
                                        inputMode="numeric"
                                        autoComplete="one-time-code"
                                        maxLength={6}
                                        value={code}
                                        onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))}
                                        required
                                        autoFocus
                                        aria-invalid={error ? true : undefined}
                                        aria-describedby={error ? 'login-error' : undefined}
                                        className="h-9 w-32 font-mono tracking-widest"
                                    />
                                </div>
                            )}

                            {error ? (
                                <p
                                    id="login-error"
                                    role="alert"
                                    className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink"
                                >
                                    {error}
                                </p>
                            ) : null}

                            <Button type="submit" disabled={isLoading} className="mt-2 w-full" size="lg">
                                {isLoading ? 'Checking...' : 'Continue'}
                            </Button>

                            <div className="flex flex-col items-center gap-1 text-sm">
                                <button
                                    type="button"
                                    className="tap-24 font-medium text-ink-3 transition-colors hover:text-ink"
                                    onClick={() => {
                                        setUseRecovery((current) => !current);
                                        setError(null);
                                    }}
                                >
                                    {useRecovery ? 'Use a code from the app instead' : 'Use a recovery code instead'}
                                </button>
                                <button
                                    type="button"
                                    className="tap-24 text-ink-4 transition-colors hover:text-ink-3"
                                    onClick={backToPassword}
                                >
                                    Start again
                                </button>
                            </div>
                        </form>
                    ) : (
                    <form onSubmit={handleLogin} className="space-y-4">
                        <div className="space-y-2">
                            <Label htmlFor="email" className="text-ink-2 text-sm font-medium">Email Address</Label>
                            <Input
                                id="email"
                                type="email"
                                placeholder="olivia@northstar.com"
                                value={email}
                                onChange={(e) => setEmail(e.target.value)}
                                required
                                aria-invalid={error ? true : undefined}
                                aria-describedby={error ? 'login-error' : undefined}
                                className="h-9"
                            />
                        </div>

                        <div className="space-y-2">
                            <Label htmlFor="password" className="text-ink-2 text-sm font-medium">Password</Label>
                            <Input
                                id="password"
                                type="password"
                                value={password}
                                onChange={(e) => setPassword(e.target.value)}
                                required
                                placeholder="••••••••"
                                aria-invalid={error ? true : undefined}
                                aria-describedby={error ? 'login-error' : undefined}
                                className="h-9"
                            />
                        </div>

                        {error ? (
                            <p
                                id="login-error"
                                role="alert"
                                className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink"
                            >
                                {error}
                            </p>
                        ) : null}

                        <Button
                            type="submit"
                            disabled={isLoading}
                            className="mt-2 w-full" size="lg"
                        >
                            {isLoading ? "Signing in..." : "Sign in"}
                        </Button>

                        <p className="text-center text-sm">
                            <Link
                                to="/forgot-password"
                                className="tap-24 font-medium text-ink-3 transition-colors hover:text-ink"
                            >
                                Forgot your password?
                            </Link>
                        </p>

                        <p className="text-center text-sm text-ink-3">
                            Don't have an account?{' '}
                            <Link to="/register" className="tap-24 font-medium text-ink hover:text-ink-2 transition-colors">
                                Sign up
                            </Link>
                        </p>
                    </form>
                    )}
                </CardContent>
            </Card>
        </div>
    );
}
