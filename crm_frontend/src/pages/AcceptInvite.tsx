// src/pages/AcceptInvite.tsx
/**
 * The page an invitation link opens.
 *
 * The person chooses their own name and password; nothing is sent to them to
 * copy. The token is in the address and it is the only thing that authorises
 * this, so without one there is nothing to show but a way to ask for a new
 * invitation.
 */

import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Compass } from 'lucide-react';
import api from '@/lib/api';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

export default function AcceptInvite() {
    const [params] = useSearchParams();
    const token = params.get('token') ?? '';
    const navigate = useNavigate();

    const [name, setName] = useState('');
    const [password, setPassword] = useState('');
    const [confirmation, setConfirmation] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        setError(null);

        if (password !== confirmation) {
            setError('The two passwords are not the same.');
            return;
        }

        setIsLoading(true);
        try {
            await api.post('/auth/invite/accept', { token, name, password });
            navigate('/login?invited=done', { replace: true });
        } catch (err: unknown) {
            const detail =
                err && typeof err === 'object' && 'response' in err
                    ? (err as { response?: { data?: { detail?: string } } }).response?.data?.detail
                    : undefined;
            setError(detail || 'That invitation could not be used. Ask for a new one.');
        } finally {
            setIsLoading(false);
        }
    };

    return (
        <div className="flex min-h-screen w-full items-center justify-center bg-[#FAFAFA] px-4">
            <Card className="w-full max-w-sm overflow-hidden rounded-md border-none bg-panel shadow-e1">
                <CardHeader className="space-y-3 pb-6 text-center">
                    <div className="mb-2 flex justify-center">
                        <div className="flex h-12 w-12 items-center justify-center rounded-md bg-panel-alt">
                            <Compass className="h-6 w-6 text-ink" strokeWidth={1.5} />
                        </div>
                    </div>
                    <CardTitle className="text-xl font-medium tracking-tight text-ink">
                        Join the workspace
                    </CardTitle>
                    <CardDescription className="text-sm text-ink-3">
                        Choose the name your colleagues will see, and a password of your own.
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    {!token ? (
                        <div className="space-y-4">
                            <p className="text-sm leading-relaxed text-ink-2" role="alert">
                                This page needs the link from the invitation email. Open that link, or
                                ask whoever invited you to send a new one.
                            </p>
                            <Link
                                to="/login"
                                className="block text-center text-sm font-medium text-ink transition-colors hover:text-ink-2"
                            >
                                Back to sign in
                            </Link>
                        </div>
                    ) : (
                        <form onSubmit={submit} className="space-y-4">
                            <div className="space-y-2">
                                <Label htmlFor="name" className="text-sm font-medium text-ink-2">
                                    Your name
                                </Label>
                                <Input
                                    id="name"
                                    value={name}
                                    onChange={(event) => setName(event.target.value)}
                                    required
                                    className="h-9"
                                />
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="password" className="text-sm font-medium text-ink-2">
                                    Password
                                </Label>
                                <Input
                                    id="password"
                                    type="password"
                                    autoComplete="new-password"
                                    value={password}
                                    onChange={(event) => setPassword(event.target.value)}
                                    required
                                    minLength={8}
                                    className="h-9"
                                />
                                <p className="text-micro text-ink-4">
                                    At least 8 characters, with a capital, a number and a symbol.
                                </p>
                            </div>
                            <div className="space-y-2">
                                <Label htmlFor="confirm" className="text-sm font-medium text-ink-2">
                                    The same password again
                                </Label>
                                <Input
                                    id="confirm"
                                    type="password"
                                    autoComplete="new-password"
                                    value={confirmation}
                                    onChange={(event) => setConfirmation(event.target.value)}
                                    required
                                    className="h-9"
                                />
                            </div>

                            {error ? (
                                <p className="text-sm text-risk" role="alert">
                                    {error}
                                </p>
                            ) : null}

                            <Button type="submit" disabled={isLoading} className="mt-2 w-full" size="lg">
                                {isLoading ? 'Joining...' : 'Join the workspace'}
                            </Button>
                        </form>
                    )}
                </CardContent>
            </Card>
        </div>
    );
}
