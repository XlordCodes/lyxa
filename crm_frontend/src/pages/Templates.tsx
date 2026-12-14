import { formatDate } from "@/lib/dates";
// src/pages/Templates.tsx
/**
 * WhatsApp templates: what this workspace has written, and what Meta said.
 *
 * The screen is built around one fact: a rejected template is only useful if
 * Meta's reason is readable next to it. So a rejected row opens up and shows the
 * reason verbatim, in the risk tint, rather than hiding it behind a tooltip or a
 * "failed" word. Everything else is a table with a status word and the one
 * action that row allows.
 *
 * Approval is not instant, so Sync is a first-class button and not a background
 * detail: it is how PENDING becomes APPROVED or REJECTED.
 */

import { Fragment, useMemo, useState } from 'react';
import { RefreshCw, Send, FileText } from 'lucide-react';
import {
  templateErrorMessage,
  useCreateWhatsAppTemplate,
  useSubmitWhatsAppTemplate,
  useSyncWhatsAppTemplates,
  useWhatsAppTemplates,
} from '@/hooks/useWhatsAppTemplates';
import { ListState } from '@/components/ui/list-state';
import { StatusPill, type StatusTone } from '@/components/ui/status-pill';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet';
import {
  TemplateCategory,
  TemplateStatus,
} from '@/types/whatsappTemplates';

const STATUS_TONE: Record<TemplateStatus, StatusTone> = {
  DRAFT: 'neutral',
  PENDING: 'attention',
  APPROVED: 'positive',
  REJECTED: 'risk',
  PAUSED: 'info',
  DISABLED: 'neutral',
};

/** DRAFT and REJECTED are the two states a template can be submitted from. */
const SUBMITTABLE: TemplateStatus[] = ['DRAFT', 'REJECTED'];

const PLACEHOLDER = /\{\{\s*(\d+)\s*\}\}/g;

function variableCount(body: string): number {
  const numbers = Array.from(body.matchAll(PLACEHOLDER)).map((m) => Number(m[1]));
  return numbers.length === 0 ? 0 : Math.max(...numbers);
}

function templateDate(value: string | null): string {
  // One convention for every date a person reads; see src/lib/dates.ts.
  return formatDate(value) || '—';
}

export function Templates() {
  const { data: templates = [], isLoading, isError, error, isFetching, refetch } =
    useWhatsAppTemplates();
  const createTemplate = useCreateWhatsAppTemplate();
  const submitTemplate = useSubmitWhatsAppTemplate();
  const syncTemplates = useSyncWhatsAppTemplates();

  const [isSheetOpen, setIsSheetOpen] = useState(false);
  const [name, setName] = useState('');
  const [language, setLanguage] = useState('en_US');
  const [category, setCategory] = useState<TemplateCategory>('UTILITY');
  const [body, setBody] = useState('');
  const [examples, setExamples] = useState('');

  const variables = useMemo(() => variableCount(body), [body]);
  const status = isLoading ? 'loading' : isError ? 'error' : templates.length === 0 ? 'empty' : 'ready';

  const resetForm = () => {
    setName('');
    setLanguage('en_US');
    setCategory('UTILITY');
    setBody('');
    setExamples('');
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();

    const exampleValues = examples
      .split(',')
      .map((value) => value.trim())
      .filter(Boolean);

    const components =
      variables > 0
        ? [
            {
              type: 'BODY' as const,
              text: body,
              example: { body_text: [exampleValues] },
            },
          ]
        : [{ type: 'BODY' as const, text: body }];

    try {
      await createTemplate.mutateAsync({ name, language, category, components });
      setIsSheetOpen(false);
      resetForm();
    } catch {
      // Shown inline under the form; the sheet stays open so the draft is not lost.
    }
  };

  return (
    <div className="mx-auto w-full max-w-7xl p-8">
      <div className="mb-8 flex items-end justify-between">
        <div>
          <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Templates</h1>
          <p className="text-[13px] font-medium tracking-tight text-ink-3">
            Messages WhatsApp will deliver to a customer who has not written in the last 24 hours.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            className="h-9 rounded-md border-line-strong px-3 text-[13px] font-medium tracking-tight"
            onClick={() => syncTemplates.mutate()}
            disabled={syncTemplates.isPending}
          >
            <RefreshCw className={`mr-2 size-4 ${syncTemplates.isPending ? 'animate-spin' : ''}`} />
            {syncTemplates.isPending ? 'Checking Meta…' : 'Sync with Meta'}
          </Button>

          <Sheet open={isSheetOpen} onOpenChange={setIsSheetOpen}>
            <SheetTrigger asChild>
              <Button className="h-9 rounded-md bg-ink px-4 text-[13px] font-medium tracking-tight text-white shadow-e1 hover:bg-ink/90">
                <FileText className="size-4" />
                New template
              </Button>
            </SheetTrigger>
            <SheetContent className="overflow-y-auto p-6 sm:max-w-md">
              <SheetHeader>
                <SheetTitle className="font-semibold tracking-tight text-ink">New template</SheetTitle>
                <SheetDescription className="text-[13px] tracking-tight text-ink-3">
                  Written here first. Nothing reaches Meta until you submit it.
                </SheetDescription>
              </SheetHeader>

              <form onSubmit={handleSubmit} className="mt-6 space-y-4">
                <div className="space-y-2">
                  <Label className="text-[13px] font-medium text-ink">Name *</Label>
                  <Input
                    required
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="order_dispatched"
                    className="h-9 border-line-strong text-[13px]"
                  />
                  <p className="text-[12px] text-ink-3">
                    Lower case letters, digits and underscores. Meta refuses anything else.
                  </p>
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <Label className="text-[13px] font-medium text-ink">Language</Label>
                    <Input
                      value={language}
                      onChange={(e) => setLanguage(e.target.value)}
                      className="h-9 border-line-strong text-[13px]"
                    />
                  </div>
                  <div className="space-y-2">
                    <Label className="text-[13px] font-medium text-ink">Category</Label>
                    <Select value={category} onValueChange={(value) => setCategory(value as TemplateCategory)}>
                      <SelectTrigger className="h-9 border-line-strong text-[13px]">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="UTILITY">Utility</SelectItem>
                        <SelectItem value="MARKETING">Marketing</SelectItem>
                        <SelectItem value="AUTHENTICATION">Authentication</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label className="text-[13px] font-medium text-ink">Body *</Label>
                  <textarea
                    required
                    value={body}
                    onChange={(e) => setBody(e.target.value)}
                    rows={4}
                    placeholder="Hi {{1}}, your order {{2}} is on its way."
                    className="w-full rounded-md border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent"
                  />
                  <p className="text-[12px] text-ink-3">
                    Variables run from {'{{1}}'} upwards with no gaps.
                  </p>
                </div>

                {variables > 0 ? (
                  <div className="space-y-2">
                    <Label className="text-[13px] font-medium text-ink">
                      Example values ({variables}) *
                    </Label>
                    <Input
                      required
                      value={examples}
                      onChange={(e) => setExamples(e.target.value)}
                      placeholder="Asha, A-1024"
                      className="h-9 border-line-strong text-[13px]"
                    />
                    <p className="text-[12px] text-ink-3">
                      Comma separated, one per variable. Meta will not review a template without them.
                    </p>
                  </div>
                ) : null}

                {createTemplate.isError ? (
                  <p role="alert" className="rounded-md border border-risk/25 bg-risk-quiet px-3 py-2 text-[12px] text-risk">
                    {templateErrorMessage(createTemplate.error)}
                  </p>
                ) : null}

                <Button
                  type="submit"
                  disabled={createTemplate.isPending}
                  className="mt-2 w-full bg-ink font-medium tracking-tight text-white shadow-e1 hover:bg-ink/90"
                >
                  {createTemplate.isPending ? 'Saving…' : 'Save draft'}
                </Button>
              </form>
            </SheetContent>
          </Sheet>
        </div>
      </div>

      {submitTemplate.isError ? (
        <p role="alert" className="mb-4 rounded-md border border-risk/25 bg-risk-quiet px-3 py-2 text-[12px] text-risk">
          {templateErrorMessage(submitTemplate.error)}
        </p>
      ) : null}

      <div className="flex flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
        <ListState
          status={status}
          noun="templates"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          rows={4}
          className="flex-1 justify-center"
          emptyTitle="No templates yet"
          emptyBody="A template is what WhatsApp delivers outside the 24-hour window: an order update, a dispatch note, an offer."
          emptyAction={
            <Button variant="outline" size="sm" onClick={() => setIsSheetOpen(true)}>
              Write your first template
            </Button>
          }
        >
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line bg-panel-alt">
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">TEMPLATE</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">STATUS</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">SUBMITTED</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">SYNCED</th>
                <th scope="col" className="px-6 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {templates.map((template) => (
                <Fragment key={template.id}>
                  <tr className="hover:bg-panel-alt">
                    <td className="px-6 py-4">
                      <p className="flex items-baseline gap-2 font-mono text-[13px] font-medium text-ink">
                        {template.name}
                        {/* One name can be approved in several languages, and
                            two rows that look identical are how the wrong one
                            gets picked. */}
                        <span className="rounded border border-line px-1.5 py-0.5 font-sans text-[11px] font-medium text-ink-2">
                          {template.language}
                        </span>
                      </p>
                      <p className="mt-0.5 text-[12px] text-ink-3">{template.category.toLowerCase()}</p>
                    </td>
                    <td className="px-6 py-4">
                      <StatusPill tone={STATUS_TONE[template.status]}>{template.status.toLowerCase()}</StatusPill>
                    </td>
                    <td className="px-6 py-4 text-[13px] text-ink-3">{templateDate(template.submitted_at)}</td>
                    <td className="px-6 py-4 text-[13px] text-ink-3">{templateDate(template.last_synced_at)}</td>
                    <td className="px-6 py-4 text-right">
                      {SUBMITTABLE.includes(template.status) ? (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={submitTemplate.isPending}
                          onClick={() => submitTemplate.mutate(template.id)}
                        >
                          <Send className="size-3.5" />
                          {template.status === 'REJECTED' ? 'Resubmit' : 'Submit'}
                        </Button>
                      ) : null}
                    </td>
                  </tr>

                  {template.status === 'REJECTED' ? (
                    <tr className="bg-risk-quiet/40">
                      <td colSpan={5} className="px-6 pb-4">
                        <p className="text-[12px] font-medium text-risk">Meta rejected this template</p>
                        <p className="mt-1 whitespace-pre-wrap text-[13px] text-risk">
                          {template.rejection_reason || 'Meta gave no reason.'}
                        </p>
                        <p className="mt-1 text-[12px] text-ink-3">
                          Fix the body or the examples, then resubmit.
                        </p>
                      </td>
                    </tr>
                  ) : null}

                  {template.status === 'PENDING' ? (
                    <tr className="bg-attention-quiet/30">
                      <td colSpan={5} className="px-6 pb-4">
                        <p className="text-[12px] text-ink-3">
                          Waiting on Meta. Sync checks the answer; approval is usually minutes, and can take a day.
                        </p>
                      </td>
                    </tr>
                  ) : null}
                </Fragment>
              ))}
            </tbody>
          </table>
        </ListState>
      </div>

      <p className="mt-4 text-[12px] text-ink-3">
        Body previews show the text as written. A template that is not approved cannot be sent, and a
        free-form message only reaches a customer within 24 hours of their own last message.
      </p>
    </div>
  );
}
