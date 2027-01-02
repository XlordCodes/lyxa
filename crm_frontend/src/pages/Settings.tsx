import api from '@/lib/api'
import { errorMessage } from '@/lib/pagination'
import { formatDate } from "@/lib/dates";
import { useState, useEffect } from 'react'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import { toast } from 'sonner'
import { CheckCircle2, Copy } from 'lucide-react'

import { useAuth } from '@/hooks/useAuth'
import { useUpdateProfile } from '@/hooks/useUpdateProfile'
import { useUpdatePassword } from '@/hooks/useUpdatePassword'
import { useTenantUsers } from '@/hooks/useTenantUsers'
import { PendingInvites } from '@/components/settings/PendingInvites'
import { useRoles } from '@/hooks/useRoles'
import { useInviteUser } from '@/hooks/useInviteUser'
import { useOpenInvites, useRevokeInvite } from '@/hooks/useOpenInvites'
import { useDeleteUser } from '@/hooks/useDeleteUser'
import { useUpdateUserRole } from '@/hooks/useUpdateUserRole'
import { useUpdateTenantCredentials } from '@/hooks/useUpdateTenantCredentials'
import { useUpdateTenant } from '@/hooks/useUpdateTenant'
import { useTenant } from '@/hooks/useTenant'
import { isUnauthorized } from '@/lib/failure'
import { RoleGuard } from '@/components/auth/RoleGuard'
import { ListState } from '@/components/ui/list-state'
import { formatMoney } from '@/lib/money'

import { Button } from '@/components/ui/button'
import { askForPassword } from "@/lib/confirm-password"
import { Input } from '@/components/ui/input'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { SignedInDevices } from '@/components/settings/SignedInDevices'
import { TwoFactorCard } from '@/components/settings/TwoFactorCard'
import { PlanCard } from '@/components/settings/PlanCard'
import { BusinessIdentityCard } from '@/components/settings/BusinessIdentityCard'
import { ModulesCard } from '@/components/settings/ModulesCard'
import { PaymentsCard } from '@/components/settings/PaymentsCard'
import { IngestKeys } from '@/components/settings/IngestKeys'
import { LeadCaptureCard } from '@/components/settings/LeadCaptureCard'
import { AutomationsCard } from '@/components/settings/AutomationsCard'
import { SequencesCard } from '@/components/settings/SequencesCard'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { ScrollArea } from '@/components/ui/scroll-area'
import { asText } from '@/lib/text';
import { WRITERS } from '@/lib/roles';
import { PipelineStagesCard } from '@/components/settings/PipelineStagesCard';

const workspaceSchema = z.object({
  // An IANA name, which is what every report groups its months by. Not an
  // offset: a place that moves its clocks twice a year has two offsets.
  timezone: z
    .string()
    .trim()
    .min(1, 'Say which zone the reports are grouped by')
    .max(64),
  currency: z
    .string()
    .trim()
    .regex(/^[A-Za-z]{3}$/, 'Use a three-letter code, such as USD or INR')
    .transform((v) => v.toUpperCase()),
  // Empty means keep messages forever, which is the default. Zero is not an
  // option: it would delete every message the moment it arrived.
  message_retention_days: z
    .string()
    .trim()
    .refine((v) => v === '' || (/^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 3650), {
      message: 'Use a whole number of days between 1 and 3650, or leave it empty',
    }),
  activity_retention_days: z
    .string()
    .trim()
    .refine((v) => v === '' || (/^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 3650), {
      message: 'Use a whole number of days between 1 and 3650, or leave it empty',
    }),
  ai_context_ttl_hours: z
    .string()
    .trim()
    .refine((v) => /^\d+$/.test(v) && Number(v) >= 1 && Number(v) <= 8760, {
      message: 'Use a whole number of hours between 1 and 8760',
    }),
})

const profileSchema = z.object({
  name: z.string().min(2, 'Name must be at least 2 characters'),
  email: z.string().email('Invalid email address'),
  phone_number: z.string().optional()
})

const passwordSchema = z.object({
  current_password: z.string().min(8, 'Current password is required'),
  new_password: z.string().min(8, 'Password must be at least 8 characters'),
  confirm_password: z.string().min(8, 'Confirm password is required')
}).refine((data) => data.new_password === data.confirm_password, {
  message: "Passwords don't match",
  path: ['confirm_password']
})

const inviteSchema = z.object({
  name: z.string().min(2, 'Name must be at least 2 characters'),
  email: z.string().email('Invalid email address'),
  role_id: z.coerce.number().int().positive('Role is required')
})

const integrationsSchema = z.object({
  resend_api_key: z.string().optional(),
  wa_access_token: z.string().optional(),
  wa_phone_number_id: z.string().optional(),
  wa_business_account_id: z.string().optional()
})

type ProfileFormValues = z.infer<typeof profileSchema>
type PasswordFormValues = z.infer<typeof passwordSchema>
type InviteFormValues = z.infer<typeof inviteSchema>

export default function Settings() {
  const { user, updateUser } = useAuth()
  const updateProfileMutation = useUpdateProfile()
  const updatePasswordMutation = useUpdatePassword()
  const {
    data: tenantUsers,
    isLoading: usersLoading,
    isError: usersError,
    error: usersErrorObj,
    isFetching: usersFetching,
    refetch: refetchUsers,
  } = useTenantUsers()
  const teamStatus = usersLoading
    ? 'loading'
    : usersError
      ? 'error'
      : (tenantUsers?.length ?? 0) === 0
        ? 'empty'
        : 'ready'
  const { data: roles, isLoading: rolesLoading } = useRoles()
  const inviteUserMutation = useInviteUser()
  const openInvites = useOpenInvites(user?.role_name?.toLowerCase() === 'admin')
  const revokeInviteMutation = useRevokeInvite()
  const deleteUserMutation = useDeleteUser()
  const updateUserRoleMutation = useUpdateUserRole()
  const updateTenantCredentialsMutation = useUpdateTenantCredentials()
  const { data: tenant } = useTenant(user?.tenant_id || null)
  const updateTenantFallback = useUpdateTenant()
  // Typed here because the tenant hook hands back the raw response, and reading
  // a field off an untyped object is what the transport-words rule refuses.
  const fallbackOwnerId =
    (tenant as { lead_assignment_fallback_user_id?: number | null } | null | undefined)
      ?.lead_assignment_fallback_user_id ?? null

  const [activeTab, setActiveTab] = useState('profile')
  const [inviteDialogOpen, setInviteDialogOpen] = useState(false)
  const [temporaryPassword, setTemporaryPassword] = useState<string | null>(null)
  const [deleteConfirmOpen, setDeleteConfirmOpen] = useState<number | null>(null)

  const profileForm = useForm<ProfileFormValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: {
      name: user?.name || '',
      email: user?.email || '',
      phone_number: user?.phone_number || ''
    }
  })

  const passwordForm = useForm<PasswordFormValues>({
    resolver: zodResolver(passwordSchema),
    defaultValues: {
      current_password: '',
      new_password: '',
      confirm_password: ''
    }
  })

  const inviteForm = useForm<z.input<typeof inviteSchema>, object, z.infer<typeof inviteSchema>>({
    resolver: zodResolver(inviteSchema),
    defaultValues: {
      name: '',
      email: '',
      role_id: 0
    }
  })

  const updateTenantMutation = useUpdateTenant()

  const workspaceForm = useForm<z.infer<typeof workspaceSchema>>({
    resolver: zodResolver(workspaceSchema),
    defaultValues: {
      timezone: 'Asia/Kolkata',
      currency: '',
      message_retention_days: '',
      activity_retention_days: '',
      ai_context_ttl_hours: '24',
    }
  })

  // Show the workspace's stored currency, and follow it if it changes
  // somewhere else: the tenant query is the source of truth, not the form.
  useEffect(() => {
    if (tenant?.currency) {
      workspaceForm.reset({
        timezone: asText(tenant.timezone, 'Asia/Kolkata'),
        currency: tenant.currency,
        // The tenant response is untyped, so these three are `any`. asText says
        // what the form field needs without pretending to know more.
        message_retention_days: asText(tenant.message_retention_days),
        activity_retention_days: asText(tenant.activity_retention_days),
        ai_context_ttl_hours: asText(tenant.ai_context_ttl_hours, '24'),
      })
    }
  }, [tenant?.currency, tenant?.timezone, tenant?.message_retention_days, tenant?.activity_retention_days, tenant?.ai_context_ttl_hours, workspaceForm])

  const onSubmitWorkspace = async (values: z.infer<typeof workspaceSchema>) => {
    if (!user?.tenant_id) return
    try {
      await updateTenantMutation.mutateAsync({
        tenantId: user.tenant_id,
        timezone: values.timezone,
        currency: values.currency,
        message_retention_days:
          values.message_retention_days === '' ? null : Number(values.message_retention_days),
        activity_retention_days:
          values.activity_retention_days === '' ? null : Number(values.activity_retention_days),
        ai_context_ttl_hours: Number(values.ai_context_ttl_hours),
      })
      toast.success(
        values.message_retention_days === ''
          ? `Workspace currency set to ${values.currency}; messages kept forever`
          : `Workspace currency set to ${values.currency}; messages kept ${values.message_retention_days} days`,
      )
    } catch (error) {
      if (isUnauthorized(error)) return
      toast.error(apiErrorDetail(error) || 'Could not save the workspace currency')
    }
  }

  const integrationsForm = useForm<z.infer<typeof integrationsSchema>>({
    resolver: zodResolver(integrationsSchema),
    defaultValues: {
      resend_api_key: '',
      wa_access_token: '',
      wa_phone_number_id: '',
      wa_business_account_id: ''
    }
  })

  useEffect(() => {
    if (roles && inviteForm.getValues('role_id') === 0) {
      const staffRole = roles.find(r => r.name.toLowerCase() === 'staff')
      if (staffRole) {
        inviteForm.setValue('role_id', staffRole.id)
      }
    }
  }, [roles, inviteForm])

  // Form failures render next to the form that failed, not as a toast that
  // vanishes: the user is looking at the form and the save is what broke.
  const [profileError, setProfileError] = useState<string | null>(null)
  const [passwordError, setPasswordError] = useState<string | null>(null)
  const [integrationsError, setIntegrationsError] = useState<string | null>(null)

  const onProfileSubmit = async (values: ProfileFormValues) => {
    setProfileError(null)
    try {
      // Strip email from payload per API contract - email is immutable
      const payload = {
        name: values.name,
        phone_number: values.phone_number
      }
      
      const updatedUser = await updateProfileMutation.mutateAsync(payload)
      updateUser(updatedUser)
      toast.success('Profile updated successfully')
    } catch (error) {
      if (isUnauthorized(error)) return
      setProfileError(apiErrorDetail(error) || 'Failed to update profile')
    }
  }

  const onPasswordSubmit = async (values: PasswordFormValues) => {
    setPasswordError(null)
    // Client side validation for password confirmation
    if (values.new_password !== values.confirm_password) {
      setPasswordError('Passwords do not match')
      return
    }
    
    try {
      // Strip confirm_password from payload per API contract
      const payload = {
        current_password: values.current_password,
        new_password: values.new_password
      }
      
      await updatePasswordMutation.mutateAsync(payload)
      toast.success('Password updated successfully')
      passwordForm.reset()
    } catch (error) {
      if (isUnauthorized(error)) return
      setPasswordError(apiErrorDetail(error) || 'Failed to update password')
    }
  }

  const onInviteSubmit = async (values: InviteFormValues) => {
    try {
      const response = await inviteUserMutation.mutateAsync(values)
      inviteForm.reset()
      if (response.emailed) {
        // An invitation was sent: no account exists until it is accepted, so
        // there is no password to show and nothing to copy.
        setTemporaryPassword(null)
        setInviteDialogOpen(false)
        toast.success(`Invitation sent to ${values.email}`)
        return
      }
      // No email key on this workspace, so the account was created now and the
      // password has to be handed over. The dialog says so rather than implying
      // an email went out.
      setTemporaryPassword(response.temporary_password)
      toast.success('User created, so share the temporary password with them')
    } catch (error) {
      toast.error(apiErrorDetail(error) || 'Failed to invite user')
    }
  }

  const onIntegrationsSubmit = async (values: z.infer<typeof integrationsSchema>) => {
    setIntegrationsError(null)
    if (!user?.tenant_id) return
    try {
      // Filter out empty strings so we don't accidentally overwrite existing keys with blanks
      const payload = Object.fromEntries(
        Object.entries(values).filter(([, v]) => v !== '')
      )
      
      await updateTenantCredentialsMutation.mutateAsync({ tenantId: user.tenant_id, data: payload })
      toast.success('Integrations updated successfully')
      integrationsForm.reset()
    } catch (error) {
      if (isUnauthorized(error)) return
      setIntegrationsError(apiErrorDetail(error) || 'Failed to update integrations')
    }
  }

  // One reader for every failure on this page: the shared one knows the app's
  // error envelope and a 422's field list, which this did not.
  const apiErrorDetail = (error: unknown): string | undefined => errorMessage(error) || undefined

  const copyToClipboard = (text: string) => {
    navigator.clipboard.writeText(text)
    toast.success('Password copied to clipboard')
  }

  return (
    <div className="container mx-auto max-w-4xl px-4 py-6 lg:px-8">
      <h1 className="text-2xl font-semibold mb-6">Settings</h1>
      
      <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
        {/* One row, scrolling sideways if it must. The grid this replaced was
            answering a question that no longer gets asked: it split the row
            because 408px was all the sidebar left on a 640 screen, and eight
            labels cannot share 408px. The rail is a drawer below lg now, so the
            row has the width it needs, and a single row that scrolls beats
            three rows of half-width buttons at any width in between. */}
        <TabsList className="flex h-auto! w-full flex-nowrap items-center justify-start gap-1 overflow-x-auto [&>*]:shrink-0">
          <TabsTrigger value="profile">Profile</TabsTrigger>
          <TabsTrigger value="security">Security</TabsTrigger>
          <TabsTrigger value="team">Team</TabsTrigger>
          <TabsTrigger value="workspace">Business</TabsTrigger>
          <TabsTrigger value="integrations">Integrations</TabsTrigger>
          <TabsTrigger value="capture">Capture</TabsTrigger>
          <TabsTrigger value="rules">Rules</TabsTrigger>
          <TabsTrigger value="modules">Modules</TabsTrigger>
        </TabsList>

        <TabsContent value="modules">
          <ModulesCard />
        </TabsContent>

        <TabsContent value="profile">
          <Card>
            <CardHeader>
              <CardTitle>Profile Information</CardTitle>
              <CardDescription>Update your account profile information</CardDescription>
            </CardHeader>
            <form onSubmit={profileForm.handleSubmit(onProfileSubmit)}>
              <CardContent className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="name">Full Name</Label>
                  <Input id="name" {...profileForm.register('name')} />
                  {profileForm.formState.errors.name && <p className="text-sm text-red-500">{profileForm.formState.errors.name.message}</p>}
                </div>

                <div className="space-y-2">
                  <Label htmlFor="email">Email Address</Label>
                  <Input id="email" type="email" {...profileForm.register('email')} disabled className="opacity-70" />
                  <p className="text-xs text-ink-3">Email address cannot be changed</p>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="phone_number">Phone Number</Label>
                  <Input id="phone_number" {...profileForm.register('phone_number')} value={profileForm.watch('phone_number') || ''} />
                  {profileForm.formState.errors.phone_number && <p className="text-sm text-red-500">{profileForm.formState.errors.phone_number.message}</p>}
                </div>
              </CardContent>
              {/* The button sat on the Phone Number field's bottom-right corner at
                  640: the footer started flush against the content. It gets its own
                  row under the field now, full width at that size, right-aligned
                  where there is room. */}
              <CardFooter className="mt-2 flex flex-col items-stretch gap-2 pt-4 sm:items-end">
                {profileError ? (
                  <p role="alert" className="w-full rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-left text-body text-ink">
                    {profileError}
                  </p>
                ) : null}
                <Button 
                  type="submit" 
                  disabled={updateProfileMutation.isPending}
                  className="w-full sm:w-auto"
                >
                  {updateProfileMutation.isPending ? 'Saving...' : 'Save Changes'}
                </Button>
              </CardFooter>
            </form>
          </Card>
        </TabsContent>

        <TabsContent value="security">
          <Card>
            <CardHeader>
              <CardTitle>Change Password</CardTitle>
              <CardDescription>Update your account password</CardDescription>
            </CardHeader>
            <form className="flex flex-col gap-4" onSubmit={passwordForm.handleSubmit(onPasswordSubmit)}>
              <CardContent className="space-y-4">
                <div className="space-y-2">
                  <Label htmlFor="current_password">Current Password</Label>
                  <Input id="current_password" type="password" {...passwordForm.register('current_password')} />
                  {passwordForm.formState.errors.current_password && <p className="text-sm text-red-500">{passwordForm.formState.errors.current_password.message}</p>}
                </div>

                <div className="space-y-2">
                  <Label htmlFor="new_password">New Password</Label>
                  <Input id="new_password" type="password" {...passwordForm.register('new_password')} />
                  {passwordForm.formState.errors.new_password && <p className="text-sm text-red-500">{passwordForm.formState.errors.new_password.message}</p>}
                </div>

                <div className="space-y-2">
                  <Label htmlFor="confirm_password">Confirm New Password</Label>
                  <Input id="confirm_password" type="password" {...passwordForm.register('confirm_password')} />
                  {passwordForm.formState.errors.confirm_password && <p className="text-sm text-red-500">{passwordForm.formState.errors.confirm_password.message}</p>}
                </div>
              </CardContent>
              <CardFooter className="flex flex-col items-end gap-2">
                {passwordError ? (
                  <p role="alert" className="w-full rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-left text-body text-ink">
                    {passwordError}
                  </p>
                ) : null}
                <Button 
                  type="submit" 
                  disabled={updatePasswordMutation.isPending}
                  className="w-full sm:w-auto"
                >
                  {updatePasswordMutation.isPending ? 'Updating...' : 'Update Password'}
                </Button>
              </CardFooter>
            </form>
          </Card>
          <TwoFactorCard />
          <SignedInDevices />
        </TabsContent>

        <TabsContent value="team">
          <RoleGuard allowedRoles={['admin']}>
            <PlanCard />
            <Card>
              <CardHeader className="flex flex-row items-center justify-between">
                <div>
                  <CardTitle>Team Members</CardTitle>
                  <CardDescription>                  People in your business, and their invitations</CardDescription>
                </div>
                <Dialog open={inviteDialogOpen} onOpenChange={setInviteDialogOpen}>
                  <DialogTrigger asChild>
                    <Button>Invite Employee</Button>
                  </DialogTrigger>
                  <DialogContent>
                    <DialogHeader>
                      <DialogTitle>Invite New Team Member</DialogTitle>
                      <DialogDescription>                      Send an invitation and a temporary password is made for them</DialogDescription>
                    </DialogHeader>
                    
                    {temporaryPassword ? (
                      <div className="space-y-4 py-4">
                        <div className="p-4 bg-green-50 border border-green-200 rounded-sm">
                          {/* An SVG tick, not an emoji: an emoji here renders as an
                              empty box on any device without that font, and this is the
                              screen that hands somebody their first password. */}
                          <p className="flex items-center gap-1.5 text-sm font-medium text-green-800 mb-2">
                            <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                            User invited successfully!
                          </p>
                          <p className="text-sm text-green-700 mb-3">Share this temporary password with the new user:</p>
                          <div className="flex items-center gap-2">
                            <code className="flex-1 bg-panel px-3 py-2 rounded border font-mono text-sm">{temporaryPassword}</code>
                            <Button size="sm" variant="secondary" onClick={() => copyToClipboard(temporaryPassword)}>
                              <Copy className="w-4 h-4" />
                            </Button>
                          </div>
                        </div>
                        <DialogFooter>
                          <Button onClick={() => {
                            setTemporaryPassword(null)
                            setInviteDialogOpen(false)
                          }}>
                            Done
                          </Button>
                        </DialogFooter>
                      </div>
                    ) : (
                      <form onSubmit={inviteForm.handleSubmit(onInviteSubmit)}>
                        <div className="space-y-4 py-4">
                          <div className="space-y-2">
                            <Label htmlFor="invite-name">Full Name</Label>
                            <Input id="invite-name" {...inviteForm.register('name')} />
                            {inviteForm.formState.errors.name && <p className="text-sm text-red-500">{inviteForm.formState.errors.name.message}</p>}
                          </div>

                          <div className="space-y-2">
                            <Label htmlFor="invite-email">Email Address</Label>
                            <Input id="invite-email" type="email" {...inviteForm.register('email')} />
                            {inviteForm.formState.errors.email && <p className="text-sm text-red-500">{inviteForm.formState.errors.email.message}</p>}
                          </div>

                          <div className="space-y-2">
                            <Label htmlFor="invite-role">Role</Label>
                            <Select 
                              onValueChange={(value) => inviteForm.setValue('role_id', parseInt(value))} 
                              value={asText(inviteForm.watch('role_id'))}
                            >
                              <SelectTrigger id="invite-role" className="w-full">
                                <SelectValue placeholder="Select a role" />
                              </SelectTrigger>
                              <SelectContent>
                                {rolesLoading ? (
                                  <SelectItem value="loading" disabled>Loading roles...</SelectItem>
                                ) : roles?.map((role) => (
                                  <SelectItem key={role.id} value={role.id.toString()} className="capitalize">
                                    {role.name}
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                            {inviteForm.formState.errors.role_id && <p className="text-sm text-red-500">{inviteForm.formState.errors.role_id.message}</p>}
                          </div>
                        </div>
                        <DialogFooter>
                          <Button type="submit" disabled={inviteUserMutation.isPending}>
                            {inviteUserMutation.isPending ? 'Inviting...' : 'Send Invitation'}
                          </Button>
                        </DialogFooter>
                      </form>
                    )}
                  </DialogContent>
                </Dialog>
              </CardHeader>
              <CardContent>
                {/* A link nobody has accepted is the one thing an admin can
                    withdraw; an accepted invitation is a user, and the thing to
                    do with a user is remove them below. */}
                {openInvites.data && openInvites.data.length > 0 ? (
                  <div className="mb-4 rounded-sm border border-line bg-panel-alt p-3">
                    <p className="mb-2 text-label font-medium text-ink">Invitations waiting</p>
                    <ul className="divide-y divide-line">
                      {openInvites.data.map((invite) => (
                        <li key={invite.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                          <div className="min-w-0">
                            <div className="break-all text-body text-ink">{invite.email}</div>
                            <div className="text-micro text-ink-3">
                              {invite.role_name ? `${invite.role_name} · ` : ''}expires{' '}
                              {formatDate(invite.expires_at)}
                            </div>
                          </div>
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={revokeInviteMutation.isPending}
                            onClick={async () => {
                              try {
                                await revokeInviteMutation.mutateAsync(invite.id)
                                toast.success('Invitation withdrawn, so the link no longer works')
                              } catch (error) {
                                toast.error(apiErrorDetail(error) || 'Could not withdraw the invitation')
                              }
                            }}
                          >
                            Withdraw
                          </Button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {/* Who takes a lead when nobody in the rotation can. Named here
                    rather than in the capture card because it is a person, and
                    the people are on this tab. */}
                <div className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium">Fallback owner</p>
                    <p className="text-micro text-ink-3">
                      Takes a lead when nobody in the round robin is available.
                    </p>
                  </div>
                  <Select
                    value={String(fallbackOwnerId ?? 'default')}
                    onValueChange={(value) => {
                      if (!user?.tenant_id) return
                      updateTenantFallback.mutate(
                        {
                          tenantId: user.tenant_id,
                          lead_assignment_fallback_user_id: value === 'default' ? null : Number(value),
                        },
                        {
                          onSuccess: () => toast.success('Fallback owner saved'),
                          onError: (error) => toast.error(errorMessage(error) || 'Could not save it'),
                        },
                      )
                    }}
                    disabled={updateTenantFallback.isPending}
                  >
                    <SelectTrigger className="h-8 w-[220px] text-xs">
                      <span className="truncate">
                        {fallbackOwnerId
                          ? tenantUsers?.find((row) => row.id === fallbackOwnerId)?.name || 'A teammate'
                          : 'The owner'}
                      </span>
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="default">The owner</SelectItem>
                      {(tenantUsers || [])
                        .filter((row) => (row.role_name || '').toLowerCase() !== 'viewer')
                        .map((row) => (
                          <SelectItem key={row.id} value={String(row.id)}>
                            {row.name || row.email}
                          </SelectItem>
                        ))}
                    </SelectContent>
                  </Select>
                </div>
                <ListState
                  status={teamStatus}
                  noun="team members"
                  error={usersErrorObj}
                  onRetry={() => refetchUsers()}
                  retrying={usersFetching}
                  rows={4}
                  emptyTitle="Only you in this workspace"
                  emptyBody="Invite a teammate with the button above. They get a temporary password and the role you pick."
                >
                  <ScrollArea className="h-[400px]">
                    {/* A member row is four facts and a control. Below the
                        breakpoint the table clipped its Role column, which is the
                        control somebody came here to use, so the same rows are
                        stacked as blocks instead. */}
                    <Table className="hidden md:table">
                       <TableHeader>
                         <TableRow>
                           <TableHead className="w-[22%]">Name</TableHead>
                           <TableHead className="w-[32%]">Email</TableHead>
                           <TableHead className="w-[190px]">Role</TableHead>
                           <TableHead className="w-[120px]">Joined</TableHead>
                           <TableHead className="w-[56px]"></TableHead>
                         </TableRow>
                       </TableHeader>
                       <TableBody>
                         {tenantUsers?.map((teamUser) => (
                           <TableRow key={teamUser.id}>
                             <TableCell className="font-medium">{teamUser.name}</TableCell>
                             {/* The address gets its own column and is allowed to
                                 wrap: a control sitting on top of it made the row
                                 read as garbled on a 1440 screen. */}
                             <TableCell className="break-all text-ink-2">{teamUser.email}</TableCell>
                             <TableCell className="capitalize">
                               {teamUser.id !== user?.id && user?.role_name?.toLowerCase() === 'admin' ? (
                                 <Select
                                   defaultValue={teamUser.role_name || 'member'}
                                   onValueChange={async (value) => {
                                     // Changing what somebody can do is a transfer of
                                     // authority, so it is confirmed like a delete.
                                     const password = await askForPassword(
                                       `Change ${teamUser.name || 'this user'}'s role to ${value}`,
                                     )
                                     if (!password) return
                                     try {
                                       await updateUserRoleMutation.mutateAsync({ user_id: teamUser.id, role_name: value, password })
                                       toast.success(`Role updated to ${value}`)
                                     } catch (error) {
                                       toast.error(apiErrorDetail(error) || 'Failed to update role')
                                     }
                                   }}
                                   disabled={updateUserRoleMutation.isPending}
                                 >
                                   {/* The label is written here rather than through
                                       SelectValue, which rendered the selected item's
                                       text twice ("Membermember") and made the control
                                       read as garbled on a 1440 screen. Wide enough for
                                       "member" and "viewer" beside the chevron. */}
                                   <SelectTrigger className="h-8 w-[150px] text-xs">
                                     <span className="truncate capitalize">
                                       {teamUser.role_name || 'member'}
                                     </span>
                                   </SelectTrigger>
                                   <SelectContent>
                                     {roles?.map((role) => (
                                       <SelectItem key={role.id} value={role.name.toLowerCase()} className="capitalize">
                                         {role.name}
                                       </SelectItem>
                                     ))}
                                   </SelectContent>
                                 </Select>
                               ) : (
                                 teamUser.role_name || 'Member'
                               )}
                             </TableCell>
                             <TableCell>
                               {/* Two separate questions, so two separate
                                   controls: Away is the person's own and they
                                   can set it; being in the rotation is an
                                   admin's decision about the workspace. */}
                               <Select
                                 value={teamUser.assignment_status || 'available'}
                                 onValueChange={async (value) => {
                                   try {
                                     await api.patch(`/roles/users/${teamUser.id}/assignment`, { status: value })
                                     toast.success(
                                       value === 'away' ? 'You are away from new leads' : 'You are taking new leads',
                                     )
                                     refetchUsers()
                                   } catch (error) {
                                     toast.error(errorMessage(error) || 'Could not change that')
                                   }
                                 }}
                               >
                                 <SelectTrigger className="h-8 w-[120px] text-xs">
                                   <span className="truncate capitalize">
                                     {teamUser.assignment_status || 'available'}
                                   </span>
                                 </SelectTrigger>
                                 <SelectContent>
                                   <SelectItem value="available">Available</SelectItem>
                                   <SelectItem value="away">Away</SelectItem>
                                 </SelectContent>
                               </Select>
                               {user?.role_name?.toLowerCase() === 'admin' ? (
                                 <label className="mt-1 flex items-center gap-1.5 text-micro text-ink-3">
                                   <input
                                     type="checkbox"
                                     className="size-3"
                                     checked={teamUser.in_lead_pool !== false}
                                     onChange={async (event) => {
                                       try {
                                         await api.patch(`/roles/users/${teamUser.id}/assignment`, {
                                           in_lead_pool: event.target.checked,
                                         })
                                         toast.success(
                                           event.target.checked ? 'In the round robin' : 'Left out of the round robin',
                                         )
                                         refetchUsers()
                                       } catch (error) {
                                         toast.error(errorMessage(error) || 'Could not change that')
                                       }
                                     }}
                                   />
                                   In rotation
                                 </label>
                               ) : null}
                             </TableCell>
                             <TableCell className="text-ink-3 text-sm">{formatDate(teamUser.created_at)}</TableCell>
                             <TableCell>
                               {teamUser.id !== user?.id && (
                                 <Button
                                   variant="ghost"
                                   size="icon-xs"
                                   onClick={() => setDeleteConfirmOpen(teamUser.id)}
                                   className="text-ink-3 hover:text-risk hover:bg-risk-quiet"
                                 >
                                   <svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>
                                 </Button>
                               )}
                             </TableCell>
                           </TableRow>
                         ))}
                       </TableBody>
                    </Table>
                    <ul className="divide-y divide-line md:hidden">
                      {tenantUsers?.map((teamUser) => (
                        <li key={`stacked-${teamUser.id}`} className="py-3">
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="font-medium">{teamUser.name}</span>
                            <span className="text-micro text-ink-3">{formatDate(teamUser.created_at)}</span>
                          </div>
                          <div className="break-all text-micro text-ink-2">{teamUser.email}</div>
                          <div className="mt-2 flex items-center justify-between gap-2">
                            {teamUser.id !== user?.id && user?.role_name?.toLowerCase() === 'admin' ? (
                              <Select
                                defaultValue={teamUser.role_name || 'member'}
                                onValueChange={async (value) => {
                                  const password = await askForPassword(
                                    `Change ${teamUser.name || 'this user'}'s role to ${value}`,
                                  )
                                  if (!password) return
                                  try {
                                    await updateUserRoleMutation.mutateAsync({ user_id: teamUser.id, role_name: value, password })
                                    toast.success(`Role updated to ${value}`)
                                  } catch (error) {
                                    toast.error(apiErrorDetail(error) || 'Failed to update role')
                                  }
                                }}
                                disabled={updateUserRoleMutation.isPending}
                              >
                                <SelectTrigger className="h-8 w-[150px] text-xs">
                                  <span className="truncate capitalize">{teamUser.role_name || 'member'}</span>
                                </SelectTrigger>
                                <SelectContent>
                                  {roles?.map((role) => (
                                    <SelectItem key={role.id} value={role.name.toLowerCase()} className="capitalize">
                                      {role.name}
                                    </SelectItem>
                                  ))}
                                </SelectContent>
                              </Select>
                            ) : (
                              <span className="capitalize text-micro">{teamUser.role_name || 'member'}</span>
                            )}
                            {teamUser.id !== user?.id && (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => setDeleteConfirmOpen(teamUser.id)}
                                className="text-ink-3 hover:text-risk hover:bg-risk-quiet"
                              >
                                Remove
                              </Button>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  </ScrollArea>
                </ListState>
                {/* Two rules a person hits here and cannot see: their own row has
                    no role control, and the last admin cannot be demoted. One
                    line answers both before they are asked. */}
                <p className="mt-3 text-micro text-ink-3">
                  You cannot change your own role, and there is always one admin
                </p>
                <PendingInvites />
               </CardContent>
             </Card>

             {/* Delete User Confirmation Dialog */}
             <Dialog open={deleteConfirmOpen !== null} onOpenChange={(open) => !open && setDeleteConfirmOpen(null)}>
               <DialogContent>
                 <DialogHeader>
                   <DialogTitle>Remove Team Member</DialogTitle>
                   <DialogDescription>
                     Remove this person <strong>{tenantUsers?.find(u => u.id === deleteConfirmOpen)?.name}</strong>                     It cannot be undone
                   </DialogDescription>
                 </DialogHeader>
                 <DialogFooter className="gap-2 sm:justify-end">
                   <Button 
                     variant="outline" 
                     onClick={() => setDeleteConfirmOpen(null)}
                   >
                     Cancel
                   </Button>
                   <Button 
                     variant="destructive"
                     onClick={async () => {
                       if (deleteConfirmOpen) {
                         const target = tenantUsers?.find(u => u.id === deleteConfirmOpen)
                         const password = await askForPassword(
                           `Remove ${target?.name || 'this user'} from the workspace`,
                         )
                         if (!password) return
                         try {
                           await deleteUserMutation.mutateAsync({ userId: deleteConfirmOpen, password })
                           toast.success('User removed')
                           setDeleteConfirmOpen(null)
                         } catch (error) {
                           toast.error(apiErrorDetail(error) || 'Failed to remove user')
                         }
                       }
                     }}
                   >
                     Remove User
                   </Button>
                 </DialogFooter>
               </DialogContent>
             </Dialog>
           </RoleGuard>
         </TabsContent>

         <TabsContent value="workspace">
           {/* The board is the workspace's, not an admin's: the list reads for
               every role, and the card itself offers the controls only to an
               admin, which is what the stage routes answer. */}
           <div className="mb-6">
             <PipelineStagesCard />
           </div>
           <RoleGuard allowedRoles={['admin']}>
             <BusinessIdentityCard />
             <Card>
               <CardHeader>
                 <CardTitle>Business</CardTitle>
                 <CardDescription>
                   Settings for everyone in your business
                 </CardDescription>
               </CardHeader>
               <form onSubmit={workspaceForm.handleSubmit(onSubmitWorkspace)}>
                 <CardContent className="space-y-4">
                   <div className="space-y-2">
                     <Label htmlFor="workspace_timezone">Reports are grouped by</Label>
                     <Input
                       id="workspace_timezone"
                       placeholder="Asia/Kolkata"
                       maxLength={64}
                       className="w-64"
                       {...workspaceForm.register('timezone')}
                     />
                     <p className="text-xs text-ink-3">
                       The zone a month ends in, such as Asia/Kolkata
                     </p>
                     {workspaceForm.formState.errors.timezone ? (
                       <p className="text-sm text-red-500">{workspaceForm.formState.errors.timezone.message}</p>
                     ) : null}
                   </div>
                   <div className="space-y-2">
                     <Label htmlFor="workspace_currency">Currency</Label>
                     <Input
                       id="workspace_currency"
                       placeholder="USD"
                       maxLength={3}
                       className="w-32 uppercase"
                       {...workspaceForm.register('currency')}
                     />
                     <p className="text-xs text-ink-3">
                       Three letters, like INR, and an invoice keeps the one it was issued in
                     </p>
                     {workspaceForm.formState.errors.currency ? (
                       <p className="text-sm text-red-500">{workspaceForm.formState.errors.currency.message}</p>
                     ) : null}
                     <p className="text-xs text-ink-3">
                       An amount of 1,200.00 will read:{' '}
                       <span className="font-medium text-ink">
                         {formatMoney(1200, workspaceForm.watch('currency'))}
                       </span>
                     </p>
                   </div>
                   <div className="space-y-2">
                     <Label htmlFor="message_retention_days">Keep WhatsApp messages for</Label>
                     <div className="flex items-center gap-2">
                       <Input
                         id="message_retention_days"
                         inputMode="numeric"
                         placeholder="Forever"
                         className="w-32"
                         {...workspaceForm.register('message_retention_days')}
                       />
                       <span className="text-sm text-ink-3">days</span>
                     </div>
                     <p className="text-xs text-ink-3">
                       Leave empty to keep every message, or set how many days to keep
                     </p>
                     {workspaceForm.formState.errors.message_retention_days ? (
                       <p className="text-sm text-red-500">
                         {workspaceForm.formState.errors.message_retention_days.message}
                       </p>
                     ) : null}
                   </div>
                   <div className="space-y-2">
                     <Label htmlFor="activity_retention_days">Keep captured activity for</Label>
                     <div className="flex items-center gap-2">
                       <Input
                         id="activity_retention_days"
                         inputMode="numeric"
                         placeholder="Forever"
                         className="w-32"
                         {...workspaceForm.register('activity_retention_days')}
                       />
                       <span className="text-sm text-ink-3">days</span>
                     </div>
                     <p className="text-xs text-ink-3">
                       Leave empty to keep everything, counted from when it happened
                     </p>
                     {workspaceForm.formState.errors.activity_retention_days ? (
                       <p className="text-sm text-red-500">
                         {workspaceForm.formState.errors.activity_retention_days.message}
                       </p>
                     ) : null}
                   </div>
                   <div className="space-y-2">
                     <Label htmlFor="ai_context_ttl_hours">Assistant remembers a conversation for</Label>
                     <div className="flex items-center gap-2">
                       <Input
                         id="ai_context_ttl_hours"
                         inputMode="numeric"
                         className="w-32"
                         {...workspaceForm.register('ai_context_ttl_hours')}
                       />
                       <span className="text-sm text-ink-3">hours</span>
                     </div>
                     <p className="text-xs text-ink-3">
                       Counted from the last question, after which the assistant stops referring back
                     </p>
                     {workspaceForm.formState.errors.ai_context_ttl_hours ? (
                       <p className="text-sm text-red-500">
                         {workspaceForm.formState.errors.ai_context_ttl_hours.message}
                       </p>
                     ) : null}
                   </div>
                 </CardContent>
                 <CardFooter>
                   <Button type="submit" disabled={updateTenantMutation.isPending}>
                     {updateTenantMutation.isPending ? 'Saving...' : 'Save Workspace'}
                   </Button>
                 </CardFooter>
               </form>
             </Card>
           </RoleGuard>
         </TabsContent>

         <TabsContent value="capture">
           <RoleGuard allowedRoles={['admin']}>
             <div className="space-y-6">
               <LeadCaptureCard />
               <IngestKeys />
             </div>
           </RoleGuard>
         </TabsContent>

         <TabsContent value="rules">
           <RoleGuard allowedRoles={['admin', 'member']}>
             <AutomationsCard />
             {/* Sequences sit beside the rules: one step is a rule, several with
                 an exit is a sequence. */}
             <SequencesCard />
           </RoleGuard>
         </TabsContent>

         <TabsContent value="integrations">
           <div className="mb-6">
             <RoleGuard allowedRoles={WRITERS}>
               <PaymentsCard />
             </RoleGuard>
           </div>
           <RoleGuard allowedRoles={['admin']}>
             <Card>
               <CardHeader>
                 <CardTitle>Connected Integrations</CardTitle>
                 <CardDescription>                 Keys for the services you send through</CardDescription>
               </CardHeader>
               <form onSubmit={integrationsForm.handleSubmit(onIntegrationsSubmit)}>
                 <CardContent className="space-y-6">
                   {/* Resend.com Details */}
                   <div className="space-y-4">
                     <div className="flex items-center justify-between">
                       <div className="flex items-center gap-2">
                         <h3 className="text-lg font-medium">Resend Email Delivery</h3>
                         {tenant?.has_resend_key ? (
                           <span className="text-xs font-semibold bg-green-100 text-green-700 px-2 py-0.5 rounded">Connected</span>
                         ) : (
                           <span className="text-xs font-semibold bg-yellow-100 text-yellow-700 px-2 py-0.5 rounded">Pending Setup</span>
                         )}
                       </div>
                     </div>
                     <div className="space-y-2">
                       <Label htmlFor="resend_api_key">                       Resend key</Label>
                       <Input id="resend_api_key" type="password" placeholder="re_..." {...integrationsForm.register('resend_api_key')} />
                       <p className="text-xs text-ink-3">Only provide a new key if you want to replace the existing one.</p>
                     </div>
                   </div>
                   
                   <hr className="border-line-strong" />
                   
                   {/*                   WhatsApp sending Details */}
                   <div className="space-y-4">
                     <div className="flex items-center justify-between">
                       <div className="flex items-center gap-2">
                         <h3 className="text-lg font-medium">                         WhatsApp sending</h3>
                         {tenant?.has_wa_credentials ? (
                           <span className="text-xs font-semibold bg-green-100 text-green-700 px-2 py-0.5 rounded">Connected</span>
                         ) : (
                           <span className="text-xs font-semibold bg-yellow-100 text-yellow-700 px-2 py-0.5 rounded">Pending Setup</span>
                         )}
                       </div>
                     </div>
                     <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                       <div className="space-y-2">
                         <Label htmlFor="wa_phone_number_id">Phone Number ID</Label>
                         <Input id="wa_phone_number_id" type="password" {...integrationsForm.register('wa_phone_number_id')} />
                       </div>
                       <div className="space-y-2">
                         <Label htmlFor="wa_business_account_id">Business Account ID</Label>
                         <Input id="wa_business_account_id" type="password" {...integrationsForm.register('wa_business_account_id')} />
                       </div>
                     </div>
                     <div className="space-y-2">
                       <Label htmlFor="wa_access_token">                       Meta access key</Label>
                       <Input id="wa_access_token" type="password" placeholder="EAA..." {...integrationsForm.register('wa_access_token')} />
                       <p className="text-xs text-ink-3">                       It needs the messaging permissions and must never expire</p>
                     </div>
                   </div>
                 </CardContent>
                 <CardFooter className="flex flex-col items-end gap-2 bg-panel-alt py-4 mt-6 border-t rounded-b-lg">
                   {integrationsError ? (
                     <p role="alert" className="w-full rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-left text-body text-ink">
                       {integrationsError}
                     </p>
                   ) : null}
                   <Button 
                     type="submit" 
                     disabled={updateTenantCredentialsMutation.isPending}
                     className="w-full sm:w-auto"
                   >
                     {updateTenantCredentialsMutation.isPending ? 'Saving...' : 'Save Integrations'}
                   </Button>
                 </CardFooter>
               </form>
             </Card>
           </RoleGuard>
         </TabsContent>
       </Tabs>
     </div>
   )
 }