/**
 * Sending a template into a conversation.
 *
 * Templates can be created, submitted to Meta and synced in Settings, and until
 * this existed nothing in the product could send one - a promise the Settings
 * screen made and the product did not keep. A template is what WhatsApp allows
 * outside the 24-hour reply window, so without this the channel works only while
 * the customer keeps talking.
 *
 * Only approved templates are offered: the server refuses an unapproved one, and
 * a list that offers it invites a failure the person cannot fix.
 */
import { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';

import api from '@/lib/api';
import { errorMessage } from '@/lib/pagination';
import { Button } from '@/components/ui/button';
import {
    Dialog,
    DialogContent,
    DialogDescription,
    DialogFooter,
    DialogHeader,
    DialogTitle,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import type { WhatsAppTemplate } from '@/types/whatsappTemplates';

type Purpose = 'enquiry' | 'service' | 'marketing';

export function SendTemplateDialog({
    to,
    open,
    onOpenChange,
}: {
    to: string;
    open: boolean;
    onOpenChange: (open: boolean) => void;
}) {
    const [templateId, setTemplateId] = useState<string>('');
    const [purpose, setPurpose] = useState<Purpose>('service');
    const [error, setError] = useState<string | null>(null);

    const templates = useQuery({
        queryKey: ['whatsapp-templates'],
        queryFn: async (): Promise<WhatsAppTemplate[]> => {
            const { data } = await api.get<WhatsAppTemplate[]>('/whatsapp/templates');
            return data ?? [];
        },
        enabled: open,
    });

    const send = useMutation({
        mutationFn: async (template: WhatsAppTemplate) => {
            await api.post('/whatsapp/send-template', {
                to,
                template_name: template.name,
                language_code: template.language,
                purpose,
            });
            return template.name;
        },
        onSuccess: (name) => {
            toast.success(`Template "${name}" sent to ${to}.`);
            onOpenChange(false);
        },
        onError: (caught) => setError(errorMessage(caught) || 'The template was not sent'),
    });

    const approved = (templates.data ?? []).filter((template) => template.status === 'APPROVED');
    const chosen = approved.find((template) => String(template.id) === templateId);

    return (
        <Dialog open={open} onOpenChange={onOpenChange}>
            <DialogContent className="sm:max-w-[460px]">
                <DialogHeader>
                    <DialogTitle>Send a template</DialogTitle>
                    <DialogDescription>
                        To {to}. Templates are the only messages WhatsApp delivers outside the 24-hour reply window.
                    </DialogDescription>
                </DialogHeader>
                <div className="space-y-3 py-3">
                    <div>
                        <Label htmlFor="template-pick">Template</Label>
                        <Select value={templateId} onValueChange={setTemplateId}>
                            <SelectTrigger id="template-pick" className="mt-1">
                                <SelectValue placeholder={approved.length ? 'Pick a template' : 'No approved templates yet'} />
                            </SelectTrigger>
                            <SelectContent>
                                {approved.map((template) => (
                                    <SelectItem key={template.id} value={String(template.id)}>
                                        {template.name} · {template.language}
                                    </SelectItem>
                                ))}
                            </SelectContent>
                        </Select>
                        {!approved.length && !templates.isLoading ? (
                            <p className="mt-1 text-micro text-ink-3">
                                Templates have to be approved by Meta before they can be sent. The list is in Settings.
                            </p>
                        ) : null}
                    </div>
                    <div>
                        <Label htmlFor="template-purpose">What this message is for</Label>
                        <Select value={purpose} onValueChange={(next) => setPurpose(next as Purpose)}>
                            <SelectTrigger id="template-purpose" className="mt-1">
                                <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                                <SelectItem value="service">Service - about their order or account</SelectItem>
                                <SelectItem value="enquiry">Enquiry - about what they asked</SelectItem>
                                <SelectItem value="marketing">Marketing - an offer</SelectItem>
                            </SelectContent>
                        </Select>
                        <p className="mt-1 text-micro text-ink-3">
                            The send is refused without the customer&apos;s consent for this purpose.
                        </p>
                    </div>
                    {error ? (
                        <p role="alert" className="rounded-sm border border-risk/30 bg-risk-quiet px-2.5 py-2 text-body text-ink">
                            {error}
                        </p>
                    ) : null}
                </div>
                <DialogFooter className="gap-2">
                    <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
                        Cancel
                    </Button>
                    <Button
                        type="button"
                        disabled={!chosen || send.isPending}
                        onClick={() => {
                            setError(null);
                            if (chosen) send.mutate(chosen);
                        }}
                    >
                        {send.isPending ? 'Sending…' : 'Send template'}
                    </Button>
                </DialogFooter>
            </DialogContent>
        </Dialog>
    );
}
