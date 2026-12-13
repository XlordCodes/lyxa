// src/pages/ForgotPassword.tsx
/**
 * "I cannot get in."
 *
 * One field, one button, and an answer that is the same whether or not the
 * address belongs to an account. That sameness is the point: a form that says
 * "no such account" is a way to ask whether somebody uses this product, one
 * address at a time.
 *
 * The page therefore never claims an email was sent. It says what the server
 * says, and it says it once.
 */

import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Compass } from 'lucide-react';
import api from '@/lib/api';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

export default function ForgotPassword() {
    const [email, setEmail] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    const [answer, setAnswer] = useState<string | null>(null);

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        setIsLoading(true);
        try {
            const response = await api.post<{ message: string }>('/auth/password-reset/request', {
                email,
            });
            setAnswer(response.data.message);
        } catch {
            // Even a failure keeps the same sentence: a different answer here
            // would tell the caller something about the address.
            setAnswer(
                'If that address belongs to an account, a link to set a new password is on its way.',
            );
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
                        Set a new password
                    </CardTitle>
                    <CardDescription className="text-sm text-ink-3">
                        {answer
                            ? 'Check that inbox, and the spam folder next to it.'
                            : 'Tell us the address you sign in with, and we will email a link.'}
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    {answer ? (
                        <div className="space-y-4">
                            <p className="text-sm leading-relaxed text-ink-2" role="status">
                                {answer}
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
                                <Label htmlFor="email" className="text-sm font-medium text-ink-2">
                                    Email address
                                </Label>
                                <Input
                                    id="email"
                                    type="email"
                                    autoComplete="email"
                                    placeholder="olivia@northstar.com"
                                    value={email}
                                    onChange={(event) => setEmail(event.target.value)}
                                    required
                                    className="h-9"
                                />
                            </div>
                            <Button type="submit" disabled={isLoading} className="mt-2 w-full" size="lg">
                                {isLoading ? 'Sending...' : 'Email me a link'}
                            </Button>
                            <p className="text-center text-sm text-ink-3">
                                <Link
                                    to="/login"
                                    className="font-medium text-ink transition-colors hover:text-ink-2"
                                >
                                    Back to sign in
                                </Link>
                            </p>
                        </form>
                    )}
                </CardContent>
            </Card>
        </div>
    );
}
