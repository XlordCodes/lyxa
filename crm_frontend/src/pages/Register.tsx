import { errorMessage } from '@/lib/pagination'
import { useCallback, useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Compass } from 'lucide-react';
import { toast } from 'sonner';

import api from '@/lib/api';
import { useAuth } from '@/hooks/useAuth';
import { useLegalDocuments } from '@/hooks/useLegalDocuments';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';

const registerSchema = z.object({
    name: z.string().min(1, 'Name is required').max(100, 'Name must be under 100 characters'),
    email: z.string().email('Please enter a valid email address'),
    password: z
        .string()
        .min(8, 'Password must be at least 8 characters')
        .regex(/[A-Z]/, 'Must contain at least one uppercase letter')
        .regex(/[a-z]/, 'Must contain at least one lowercase letter')
        .regex(/\d/, 'Must contain at least one digit')
        .regex(/[!@#$%^&*(),.?":{}|<>]/, 'Must contain at least one special character'),
});

type RegisterFormData = z.infer<typeof registerSchema>;

interface Challenge {
    id: string;
    question: string;
}

export default function Register() {
    const [isLoading, setIsLoading] = useState(false);
    // The acceptance is part of signing up, not a notice beside it: the button
    // stays disabled until the box is ticked, and what gets sent is the version
    // the page actually showed.
    const [accepted, setAccepted] = useState(false);
    // The challenge a signup has to get past. Fetched when the page opens and
    // again after a refusal, because a challenge is worth one attempt: the
    // server has already spent the one that was on screen.
    const [challenge, setChallenge] = useState<Challenge | null>(null);
    const [captchaAnswer, setCaptchaAnswer] = useState('');
    const { data: legalDocuments = [] } = useLegalDocuments();
    const termsVersion = legalDocuments.find((row) => row.document === 'terms')?.version ?? 'unpublished';
    const privacyVersion = legalDocuments.find((row) => row.document === 'privacy')?.version ?? 'unpublished';
    const documentsPublished = legalDocuments.some((row) => row.published);
    const { register: registerFn } = useAuth();
    const navigate = useNavigate();

    const askForChallenge = useCallback(async () => {
        try {
            const { data } = await api.get<Challenge>('/auth/captcha');
            // A body without a question is not a challenge: setting one anyway
            // would leave the field with an empty label and the form sending an
            // id that means nothing.
            if (typeof data?.id === 'string' && typeof data?.question === 'string') {
                setChallenge({ id: data.id, question: data.question });
            } else {
                setChallenge(null);
            }
            setCaptchaAnswer('');
        } catch {
            // A question that cannot be fetched is not a reason to hide the form:
            // the submit will say what went wrong.
            setChallenge(null);
        }
    }, []);

    useEffect(() => {
        void askForChallenge();
    }, [askForChallenge]);

    const {
        control,
        handleSubmit,
        formState: { errors, isValid },
    } = useForm<RegisterFormData>({
        resolver: zodResolver(registerSchema),
        mode: 'onChange',
        defaultValues: {
            name: '',
            email: '',
            password: '',
        },
    });

    const onSubmit = async (data: RegisterFormData) => {
        setIsLoading(true);

        try {
            await registerFn(
                data.name,
                data.email,
                data.password,
                {
                    terms: termsVersion,
                    privacy: privacyVersion,
                },
                { id: challenge?.id ?? '', answer: captchaAnswer },
            );
            toast.success('Account created, so sign in');
            navigate('/login', { replace: true });
        } catch (err: unknown) {
            toast.error(errorMessage(err) || 'Registration failed. Please try again.');
            // The question on screen is spent either way, so a second try gets a
            // fresh one rather than the same answer being sent twice.
            await askForChallenge();
        } finally {
            setIsLoading(false);
        }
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
                        Create Account
                    </CardTitle>
                    <CardDescription className="text-ink-3 text-sm">
                        Get started with Lyxa CRM.
                    </CardDescription>
                </CardHeader>
                <CardContent>
                    <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
                        <Controller
                            name="name"
                            control={control}
                            render={({ field }) => (
                                <div className="space-y-2">
                                    <Label htmlFor="name" className="text-ink-2 text-sm font-medium">Full Name</Label>
                                    <Input
                                        id="name"
                                        type="text"
                                        placeholder="Olivia Chen"
                                        value={field.value || ''}
                                        onChange={field.onChange}
                                        onBlur={field.onBlur}
                                        name={field.name}
                                        ref={field.ref}
                                        aria-invalid={errors.name ? true : undefined}
                                        aria-describedby={errors.name ? "name-error" : undefined}
                                        className="h-9"
                                    />
                                    {errors.name && <p id="name-error" role="alert" className="text-micro font-normal text-risk">{errors.name.message}</p>}
                                </div>
                            )}
                        />

                        <Controller
                            name="email"
                            control={control}
                            render={({ field }) => (
                                <div className="space-y-2">
                                    <Label htmlFor="email" className="text-ink-2 text-sm font-medium">Email Address</Label>
                                    <Input
                                        id="email"
                                        type="email"
                                        placeholder="olivia@lyxa.com"
                                        value={field.value || ''}
                                        onChange={field.onChange}
                                        onBlur={field.onBlur}
                                        name={field.name}
                                        ref={field.ref}
                                        aria-invalid={errors.email ? true : undefined}
                                        aria-describedby={errors.email ? "email-error" : undefined}
                                        className="h-9"
                                    />
                                    {errors.email && <p id="email-error" role="alert" className="text-micro font-normal text-risk">{errors.email.message}</p>}
                                </div>
                            )}
                        />

                        <Controller
                            name="password"
                            control={control}
                            render={({ field }) => (
                                <div className="space-y-2">
                                    <Label htmlFor="password" className="text-ink-2 text-sm font-medium">Password</Label>
                                    <Input
                                        id="password"
                                        type="password"
                                        placeholder="••••••••"
                                        value={field.value || ''}
                                        onChange={field.onChange}
                                        onBlur={field.onBlur}
                                        name={field.name}
                                        ref={field.ref}
                                        aria-invalid={errors.password ? true : undefined}
                                        aria-describedby={errors.password ? "password-error" : undefined}
                                        className="h-9"
                                    />
                                    {errors.password ? (
                                        <p id="password-error" role="alert" className="text-micro font-normal text-risk">{errors.password.message}</p>
                                    ) : (
                                        <p className="text-[11px] text-ink-3">
                                            Min 8 chars, uppercase, lowercase, digit, and special character.
                                        </p>
                                    )}
                                </div>
                            )}
                        />

                        <div className="flex items-start gap-2 pt-1">
                            <Checkbox
                                id="legal-acceptance"
                                aria-label="I accept the terms of service and the privacy notice"
                                checked={accepted}
                                onCheckedChange={(value) => setAccepted(value === true)}
                                className="mt-0.5 min-h-6 min-w-6"
                            />
                            <div className="text-micro leading-5 text-ink-2">
                                <Label htmlFor="legal-acceptance" className="text-micro font-normal">
                                    I accept the terms of service and the privacy notice
                                </Label>
                                {documentsPublished ? null : ' (not yet published in this deployment)'}
                                {' · '}
                                <Link to="/terms" target="_blank" className="underline tap-24">Read the terms</Link>
                                {' · '}
                                <Link to="/privacy" target="_blank" className="underline tap-24">Read the privacy notice</Link>
                            </div>
                        </div>

                        {/* The question a signup has to answer. It sits last,
                            right above the button, so the answer is typed with
                            the form in view rather than hunted for at the top. */}
                        <div className="space-y-2">
                            <Label htmlFor="captcha-answer" className="text-ink-2 text-sm font-medium">
                                {challenge ? challenge.question : 'One question to check you are a person'}
                            </Label>
                            <Input
                                id="captcha-answer"
                                type="text"
                                inputMode="numeric"
                                autoComplete="off"
                                value={captchaAnswer}
                                onChange={(event) => setCaptchaAnswer(event.target.value)}
                                className="h-9"
                            />
                            {challenge ? null : (
                                <p className="text-micro text-ink-3">
                                    The question could not be fetched.{' '}
                                    <Button
                                        type="button"
                                        variant="outline"
                                        className="h-6 px-2 text-micro"
                                        onClick={() => void askForChallenge()}
                                    >
                                        Try again
                                    </Button>
                                </p>
                            )}
                        </div>

                        <Button
                            type="submit"
                            disabled={isLoading || !isValid || !accepted || !challenge || !captchaAnswer.trim()}
                            className="mt-2 w-full" size="lg"
                        >
                            {isLoading ? "Creating account..." : "Create account"}
                        </Button>

                        <p className="text-center text-sm text-ink-3">
                            Already have an account?{' '}
                            <Link to="/login" className="tap-24 font-medium text-ink hover:text-ink-2 transition-colors">
                                Sign in
                            </Link>
                        </p>
                    
</form>
                </CardContent>
            </Card>
        </div>
    );
}
