import { errorMessage } from '@/lib/pagination'
import { useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useForm, Controller } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Compass } from 'lucide-react';
import { toast } from 'sonner';

import { useAuth } from '@/hooks/useAuth';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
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

export default function Register() {
    const [isLoading, setIsLoading] = useState(false);
    const { register: registerFn } = useAuth();
    const navigate = useNavigate();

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
            await registerFn(data.name, data.email, data.password);
            toast.success('Account created successfully. Please sign in.');
            navigate('/login', { replace: true });
        } catch (err: unknown) {
            toast.error(errorMessage(err) || 'Registration failed. Please try again.');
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
                        Get started with Northstar CRM.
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
                                        placeholder="olivia@northstar.com"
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

                        <Button
                            type="submit"
                            disabled={isLoading || !isValid}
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
