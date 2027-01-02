import { formatDateTime } from "@/lib/dates";
// src/pages/Campaigns.tsx
/**
 * Campaigns: build one from a segment, and see what it did.
 *
 * The screen is organised around one number: how many people this will actually
 * reach. A campaign that says "1,240 contacts" and reaches 800 because 440 never
 * agreed to marketing is a campaign that lies, so the builder shows matched and
 * eligible side by side, and the reasons for the gap, before anything is queued.
 *
 * Templates come from the registry, and only the approved ones are offered: the
 * API refuses anything else, and offering a pending template would be a button
 * that always fails.
 */

import { useMemo, useState } from 'react';
import { Plus, Send, Users, AlertTriangle, Check, X } from 'lucide-react';
import {
  CampaignDetail,
  SegmentDefinition,
  SegmentRule,
  campaignErrorMessage,
  useCampaignDetail,
  useCampaigns,
  useCreateCampaign,
  useCreateSegment,
  usePreviewSegment,
  useResendHeld,
  useSegmentFields,
  useSegments,
} from '@/hooks/useCampaigns';
import { useWhatsAppTemplates } from '@/hooks/useWhatsAppTemplates';
import { useSendAllowance } from '@/hooks/useSendAllowance';
import { useCanWrite } from '@/hooks/useCanWrite';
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

const STATUS_TONE: Record<string, StatusTone> = {
  queued: 'attention',
  scheduled: 'info',
  running: 'attention',
  completed: 'positive',
  failed: 'risk',
  // Every message was held back by the per-minute limit rather than failing:
  // attention, not risk, because nothing is wrong with the campaign.
  held: 'attention',
  partial: 'attention',
};

/**
 * The word a person reads for a campaign's state.
 *
 * "Held" is what the code calls a message the per-minute limit stopped; a shop
 * owner reads "not sent". A status name that describes the system is the thing
 * this whole sweep is about.
 */
const STATUS_WORD: Record<string, string> = {
  queued: 'Waiting to send',
  scheduled: 'Scheduled',
  running: 'Sending',
  completed: 'Sent',
  failed: 'Could not send',
  partial: 'Partly sent',
  held: 'Not sent',
};

const NEW_SEGMENT = 'new';

function variableCount(body: string): number {
  const numbers = Array.from(body.matchAll(/\{\{\s*(\d+)\s*\}\}/g)).map((m) => Number(m[1]));
  return numbers.length === 0 ? 0 : Math.max(...numbers);
}

function countOf(counts: Record<string, number>, key: string): number {
  return counts[key] ?? 0;
}

function totalOf(counts: Record<string, number>): number {
  return Object.values(counts).reduce((sum, n) => sum + n, 0);
}

export function Campaigns() {
  const { data: campaigns = [], isLoading, isError, error, isFetching, refetch } = useCampaigns();
  const { data: segments = [] } = useSegments();
  const { data: fields } = useSegmentFields();
  const { data: templates = [] } = useWhatsAppTemplates();
  const approvedTemplates = templates.filter((t) => t.status === 'APPROVED');

  const createCampaign = useCreateCampaign();
  const allowance = useSendAllowance();
  const createSegment = useCreateSegment();
  const preview = usePreviewSegment();
  const canWrite = useCanWrite();

  const [isOpen, setIsOpen] = useState(false);
  const [detailId, setDetailId] = useState<number | null>(null);
  const { data: detail } = useCampaignDetail(detailId);

  // --- builder state ---
  const [name, setName] = useState('');
  const [channel, setChannel] = useState('whatsapp');
  // A template is a name and a language. Storing only the name meant two
  // languages of the same template were one option in the list and the send
  // always used the default language, whichever row the person had picked.
  const [templateChoice, setTemplateChoice] = useState('');
  const [templateName, templateLanguage] = templateChoice
    ? templateChoice.split('::')
    : ['', 'en_US'];
  const [emailSubject, setEmailSubject] = useState('');
  const [emailBody, setEmailBody] = useState('');
  const [segmentChoice, setSegmentChoice] = useState<string>('');
  const [newSegmentName, setNewSegmentName] = useState('');
  const [match, setMatch] = useState<'all' | 'any'>('all');
  const [rules, setRules] = useState<SegmentRule[]>([{ field: 'created_at', op: 'after', value: '2000-01-01' }]);
  const [tokens, setTokens] = useState<string[]>([]);

  const chosenTemplate = approvedTemplates.find(
    (t) => t.name === templateName && t.language === (templateLanguage || 'en_US'),
  );
  const bodyText = useMemo(() => {
    const body = chosenTemplate?.components.find((c) => c.type === 'BODY');
    return typeof body?.text === 'string' ? body.text : '';
  }, [chosenTemplate]);
  const variables = channel === 'whatsapp' ? variableCount(bodyText) : 0;

  const definition: SegmentDefinition = { match, rules };
  const usingNewSegment = segmentChoice === NEW_SEGMENT;

  const canPreview =
    (usingNewSegment ? rules.length > 0 : Boolean(segmentChoice)) &&
    (channel === 'email' || Boolean(templateName));

  const reset = () => {
    setName('');
    setChannel('whatsapp');
    setTemplateChoice('');
    setEmailSubject('');
    setEmailBody('');
    setSegmentChoice('');
    setNewSegmentName('');
    setMatch('all');
    setRules([{ field: 'created_at', op: 'after', value: '2000-01-01' }]);
    setTokens([]);
    preview.reset();
  };

  const runPreview = () => {
    preview.mutate({
      segment_id: usingNewSegment ? undefined : Number(segmentChoice),
      definition: usingNewSegment ? definition : undefined,
      channel,
      template_name: templateName,
      language_code: templateLanguage || 'en_US',
      personalisation: tokens.filter(Boolean),
    });
  };

  const submit = async () => {
    let segmentId: number | null = usingNewSegment ? null : Number(segmentChoice);
    try {
      if (usingNewSegment) {
        if (!newSegmentName.trim()) {
          throw new Error('Give the segment a name so it can be used again.');
        }
        const segment = await createSegment.mutateAsync({ name: newSegmentName.trim(), definition });
        segmentId = segment.id;
        setSegmentChoice(String(segment.id));
      }
      await createCampaign.mutateAsync({
        name,
        channel,
        segment_id: segmentId as number,
        template_name: templateName,
        language_code: templateLanguage || 'en_US',
        personalisation: tokens.filter(Boolean),
        ...(channel === 'email'
          ? { email_subject: emailSubject, email_body: emailBody }
          : {}),
      });
      setIsOpen(false);
      reset();
    } catch {
      // The message is on the form; the draft stays.
    }
  };

  const status = isLoading ? 'loading' : isError ? 'error' : campaigns.length === 0 ? 'empty' : 'ready';
  const formError =
    (createCampaign.error && campaignErrorMessage(createCampaign.error)) ||
    (createSegment.error && campaignErrorMessage(createSegment.error)) ||
    (preview.error && campaignErrorMessage(preview.error)) ||
    null;

  return (
    <div className="mx-auto w-full max-w-7xl p-8">
      <div className="mb-8 flex items-end justify-between">
        <div>
          <h1 className="mb-2 text-2xl font-bold tracking-tight text-ink">Campaigns</h1>
          <p className="text-[13px] font-medium tracking-tight text-ink-3">
            One message to a group of customers, checked before it queues
          </p>
        </div>
        <Sheet open={isOpen} onOpenChange={(open) => { setIsOpen(open); if (!open) reset(); }}>
          {canWrite ? (
            <SheetTrigger asChild>
              <Button className="h-9 rounded-md bg-ink px-4 text-[13px] font-medium tracking-tight text-white shadow-e1 hover:bg-ink/90">
                <Plus className="size-4" />
                New campaign
              </Button>
            </SheetTrigger>
          ) : null}
          <SheetContent className="overflow-y-auto p-6 sm:max-w-xl">
            <SheetHeader>
              <SheetTitle className="font-semibold tracking-tight text-ink">New campaign</SheetTitle>
              <SheetDescription className="text-[13px] tracking-tight text-ink-3">
                Pick who it is for and what it says, then preview it before anything sends
              </SheetDescription>
            </SheetHeader>

            <form
              className="mt-6 space-y-5"
              onSubmit={(event) => {
                event.preventDefault();
                submit();
              }}
            >
              <div className="space-y-2">
                <Label className="text-[13px] font-medium text-ink">Campaign name *</Label>
                <Input required value={name} onChange={(e) => setName(e.target.value)} placeholder="March offer" className="h-9 border-line-strong text-[13px]" />
              </div>

              <div className="grid grid-cols-2 gap-4">
                <div className="space-y-2">
                  <Label className="text-[13px] font-medium text-ink">Channel</Label>
                  <Select value={channel} onValueChange={(v) => { setChannel(v); setTemplateChoice(''); setTokens([]); }}>
                    <SelectTrigger className="h-9 border-line-strong text-[13px]"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="whatsapp">WhatsApp</SelectItem>
                      <SelectItem value="email">Email</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                {channel === 'whatsapp' ? (
                  <div className="space-y-2">
                    <Label className="text-[13px] font-medium text-ink">Template *</Label>
                    <Select
                      value={templateChoice}
                      onValueChange={(v) => {
                        setTemplateChoice(v);
                        const [name, language] = v.split('::');
                        const t = approvedTemplates.find(
                          (x) => x.name === name && x.language === language,
                        );
                        const body = t?.components.find((c) => c.type === 'BODY');
                        const count = typeof body?.text === 'string' ? variableCount(body.text) : 0;
                        setTokens(Array.from({ length: count }, () => ''));
                      }}
                    >
                      <SelectTrigger className="h-9 border-line-strong text-[13px]"><SelectValue placeholder="Approved only" /></SelectTrigger>
                      <SelectContent>
                        {approvedTemplates.length === 0 ? (
                          <SelectItem value="none" disabled>No approved templates yet</SelectItem>
                        ) : (
                          approvedTemplates.map((t) => {
                            const sameName = approvedTemplates.filter((x) => x.name === t.name).length > 1;
                            return (
                              <SelectItem key={t.id} value={`${t.name}::${t.language}`}>
                                {sameName || t.language !== 'en_US' ? `${t.name} (${t.language})` : t.name}
                              </SelectItem>
                            );
                          })
                        )}
                      </SelectContent>
                    </Select>
                  </div>
                ) : null}
              </div>

              {channel === 'email' ? (
                <>
                  <div className="space-y-2">
                    <Label className="text-[13px] font-medium text-ink">Subject *</Label>
                    <Input required value={emailSubject} onChange={(e) => setEmailSubject(e.target.value)} className="h-9 border-line-strong text-[13px]" />
                  </div>
                  <div className="space-y-2">
                    <Label className="text-[13px] font-medium text-ink">Body *</Label>
                    <textarea required value={emailBody} onChange={(e) => setEmailBody(e.target.value)} rows={4} className="w-full rounded-md border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-accent" />
                    <p className="text-[12px] text-ink-3">An unsubscribe link is added to every marketing email automatically.</p>
                  </div>
                </>
              ) : null}

              {/* Segment */}
              <div className="space-y-2">
                <Label className="text-[13px] font-medium text-ink">Who it is for *</Label>
                <Select value={segmentChoice} onValueChange={setSegmentChoice}>
                  <SelectTrigger className="h-9 border-line-strong text-[13px]"><SelectValue placeholder="Choose a segment" /></SelectTrigger>
                  <SelectContent>
                    {segments.map((s) => (
                      <SelectItem key={s.id} value={String(s.id)}>{s.name}</SelectItem>
                    ))}
                    <SelectItem value={NEW_SEGMENT}>Build a new segment…</SelectItem>
                  </SelectContent>
                </Select>
                {segmentChoice && !usingNewSegment ? (
                  <p className="text-[12px] text-ink-3">
                    {segments.find((s) => String(s.id) === segmentChoice)?.described}
                  </p>
                ) : null}
                <p className="text-[12px] text-ink-3">
                  A group picks the records, and each person's permission is checked when you send
                </p>
              </div>

              {usingNewSegment ? (
                <div className="space-y-3 rounded-md border border-line bg-panel-alt p-3">
                  <Input value={newSegmentName} onChange={(e) => setNewSegmentName(e.target.value)} placeholder="Group name, like Regulars in Chennai" className="h-9 border-line-strong text-[13px]" />
                  <div className="flex items-center gap-2 text-[12px] text-ink-3">
                    <span>Match</span>
                    <Select value={match} onValueChange={(v) => setMatch(v as 'all' | 'any')}>
                      <SelectTrigger className="h-8 w-24 border-line-strong text-[12px]"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value="all">all rules</SelectItem>
                        <SelectItem value="any">any rule</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  {rules.map((rule, index) => {
                    const spec = fields?.fields.find((f) => f.name === rule.field);
                    const needsValue = !['is_empty', 'exists'].includes(rule.op);
                    return (
                      <div key={index} className="grid grid-cols-[1fr_1fr_1fr_auto] items-center gap-2">
                        <Select
                          value={rule.field}
                          onValueChange={(v) => {
                            const next = [...rules];
                            const spec2 = fields?.fields.find((f) => f.name === v);
                            next[index] = { field: v, op: spec2?.ops[0] ?? 'contains', value: '' };
                            setRules(next);
                          }}
                        >
                          <SelectTrigger className="h-8 border-line-strong text-[12px]"><SelectValue /></SelectTrigger>
                          <SelectContent>
                            {(fields?.fields ?? []).map((f) => (
                              <SelectItem key={f.name} value={f.name}>{f.label}</SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <Select
                          value={rule.op}
                          onValueChange={(v) => {
                            const next = [...rules];
                            next[index] = { ...next[index], op: v };
                            setRules(next);
                          }}
                        >
                          <SelectTrigger className="h-8 border-line-strong text-[12px]"><SelectValue /></SelectTrigger>
                          <SelectContent>
                            {(spec?.ops ?? ['contains']).map((op) => (
                              <SelectItem key={op} value={op}>{op.replace('_', ' ')}</SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        {needsValue ? (
                          <Input
                            value={String(rule.value ?? '')}
                            onChange={(e) => {
                              const next = [...rules];
                              next[index] = { ...next[index], value: e.target.value };
                              setRules(next);
                            }}
                            className="h-8 border-line-strong text-[12px]"
                          />
                        ) : <span />}
                        <Button
                          type="button"
                          variant="ghost"
                          size="icon"
                          className="size-8"
                          aria-label="Remove rule"
                          onClick={() => setRules(rules.filter((_, i) => i !== index))}
                        >
                          <X className="size-3.5" />
                        </Button>
                      </div>
                    );
                  })}
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => setRules([...rules, { field: 'name', op: 'contains', value: '' }])}
                  >
                    Add rule
                  </Button>
                </div>
              ) : null}

              {/* Personalisation */}
              {variables > 0 ? (
                <div className="space-y-2">
                  <Label className="text-[13px] font-medium text-ink">
                    Variables in "{templateName}" ({templateLanguage}) · {variables}
                  </Label>
                  {Array.from({ length: variables }, (_, i) => (
                    <Input
                      key={i}
                      value={tokens[i] ?? ''}
                      onChange={(e) => {
                        const next = [...tokens];
                        next[i] = e.target.value;
                        setTokens(next);
                      }}
                      placeholder={i === 0 ? 'e.g. {name|there}' : 'e.g. {company|a local business}'}
                      className="h-9 border-line-strong font-mono text-[12px]"
                    />
                  ))}
                  <p className="text-[12px] text-ink-3">
                    One value per variable. <span className="font-mono">{'{field|fallback}'}</span>                    fills from the customer, or uses the fallback when that field is empty
                  </p>
                </div>
              ) : null}

              <div className="flex items-center gap-2">
                <Button type="button" variant="outline" size="sm" disabled={!canPreview || preview.isPending} onClick={runPreview}>
                  {preview.isPending ? 'Checking…' : 'Preview audience'}
                </Button>
                {preview.data ? (
                  <p className="text-[12px] text-ink-3">
                    <span className="font-medium text-ink">{preview.data.eligible}</span> will receive it, of{' '}
                    <span className="font-medium text-ink">{preview.data.matched}</span> matched,{' '}
                    <span className="font-medium text-ink">{preview.data.skipped.length}</span> skipped.
                  </p>
                ) : null}
              </div>

              {preview.data?.skipped.length ? (
                <div className="rounded-md border border-attention/25 bg-attention-quiet px-3 py-2">
                  <p className="text-[12px] font-medium text-attention">Not receiving it</p>
                  <ul className="mt-1 space-y-0.5">
                    {preview.data.skipped.slice(0, 5).map((s) => (
                      <li key={s.contact_id} className="text-[12px] text-ink-2">
                        {s.name}: {s.reason}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {preview.data?.sample.length ? (
                <div className="rounded-md border border-line bg-panel-alt px-3 py-2">
                  <p className="text-[12px] font-medium text-ink">What the first few will read</p>
                  {preview.data.sample.some((s) => /\{\{\d+\}\}/.test(s.text ?? '')) ? (
                    <p className="mt-1 text-[12px] text-ink-2">
                      One field still has no value, so fill it above and preview again
                    </p>
                  ) : (
                    preview.data.sample.map((s) => (
                      <p key={s.contact_id} className="mt-1 text-[12px] text-ink-2">
                        <span className="font-medium">{s.name}:</span> {s.text ?? s.values.join(' · ')}
                      </p>
                    ))
                  )}
                </div>
              ) : null}

              {allowance.data && allowance.data.limit > 0 ? (
                <div className="rounded-md border border-line bg-panel-alt px-3 py-2">
                  <div className="flex items-baseline justify-between gap-2">
                    <p className="text-[12px] font-medium text-ink">
                      {allowance.data.remaining} of {allowance.data.limit} messages left today
                    </p>
                    <p className="text-[12px] text-ink-3">{allowance.data.percent_used}% used</p>
                  </div>
                  <div
                    role="progressbar"
                    aria-valuenow={allowance.data.percent_used ?? 0}
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-label="Messages sent today"
                    className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-line"
                  >
                    <div
                      className={
                        (allowance.data.percent_used ?? 0) >= 90
                          ? 'h-full rounded-full bg-risk'
                          : (allowance.data.percent_used ?? 0) >= 70
                            ? 'h-full rounded-full bg-attention'
                            : 'h-full rounded-full bg-primary'
                      }
                      style={{ width: `${Math.min(100, allowance.data.percent_used ?? 0)}%` }}
                    />
                  </div>
                  <p className="mt-1 text-[12px] text-ink-3">
                    The day resets at midnight IST.
                  </p>
                </div>
              ) : null}

              {formError ? (
                <p role="alert" className="rounded-md border border-risk/25 bg-risk-quiet px-3 py-2 text-[12px] text-risk">
                  {formError}
                </p>
              ) : null}

              <Button
                type="submit"
                disabled={createCampaign.isPending || createSegment.isPending || !name || !canPreview}
                className="w-full bg-ink font-medium tracking-tight text-white shadow-e1 hover:bg-ink/90"
              >
                <Send className="size-4" />
                {createCampaign.isPending ? 'Queueing…' : 'Send campaign'}
              </Button>
            </form>
          </SheetContent>
        </Sheet>
      </div>

      <div className="flex flex-col overflow-hidden rounded-md border border-line bg-panel shadow-e1">
        <ListState
          status={status}
          noun="campaigns"
          error={error}
          onRetry={() => refetch()}
          retrying={isFetching}
          rows={4}
          className="flex-1 justify-center"
          emptyTitle="No campaigns yet"
          emptyBody="A campaign is one message to a group of customers: an offer, a restock notice, a reminder."
          emptyAction={
            canWrite ? (
              <Button variant="outline" size="sm" onClick={() => setIsOpen(true)}>
                Build your first campaign
              </Button>
            ) : undefined
          }
        >
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-line bg-panel-alt">
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">CAMPAIGN</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">STATUS</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">SENT</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">NOT SENT</th>
                <th scope="col" className="px-6 py-3 text-[12px] font-semibold tracking-tight text-ink">QUEUED</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {campaigns.map((campaign) => {
                const sent = countOf(campaign.counts, 'sent');
                const skipped = countOf(campaign.counts, 'skipped');
                const failed = countOf(campaign.counts, 'failed');
                const pending = countOf(campaign.counts, 'pending');
                const total = totalOf(campaign.counts);
                const progress = total === 0 ? 0 : Math.round(((sent + skipped + failed) / total) * 100);
                return (
                  <tr
                    key={campaign.id}
                    className="cursor-pointer hover:bg-panel-alt"
                    onClick={() => setDetailId(campaign.id)}
                  >
                    <td className="px-6 py-4">
                      <p className="text-[13px] font-medium text-ink">{campaign.name}</p>
                      <p className="mt-0.5 text-[12px] text-ink-3">
                        {campaign.channel} · {campaign.template_name || 'no template'}
                        {campaign.template_name ? ` (${campaign.language_code})` : ''}
                      </p>
                    </td>
                    <td className="px-6 py-4">
                      <StatusPill tone={STATUS_TONE[campaign.status] ?? 'neutral'}>
                        {STATUS_WORD[campaign.status] ?? campaign.status}
                      </StatusPill>
                    </td>
                    <td className="px-6 py-4 text-[13px] text-ink">
                      {sent}
                      {total ? <span className="text-ink-3"> / {total}</span> : null}
                      <div className="mt-1 h-1 w-24 rounded-full bg-sunken">
                        <div className="h-1 rounded-full bg-positive" style={{ width: `${progress}%` }} />
                      </div>
                    </td>
                    <td className="px-6 py-4 text-[13px] text-ink-2">
                      {skipped + failed > 0 ? (
                        <span className="inline-flex items-center gap-1 text-attention">
                          <AlertTriangle className="size-3.5" /> {skipped + failed}
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-ink-3"><Check className="size-3.5" /> none</span>
                      )}
                    </td>
                    <td className="px-6 py-4 text-[13px] text-ink-3">
                      {pending > 0 ? <span className="inline-flex items-center gap-1"><Users className="size-3.5" /> {pending}</span> : '—'}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </ListState>
      </div>

      {/* Detail */}
      <Sheet open={detailId !== null} onOpenChange={(open) => { if (!open) setDetailId(null); }}>
        <SheetContent className="overflow-y-auto p-6 sm:max-w-lg">
          {detail ? <CampaignReport campaign={detail} /> : <p className="text-[13px] text-ink-3">Loading…</p>}
        </SheetContent>
      </Sheet>
    </div>
  );
}

export function CampaignReport({ campaign }: { campaign: CampaignDetail }) {
  const total = totalOf(campaign.counts);
  const resend = useResendHeld();
  const canWrite = useCanWrite();
  const held = countOf(campaign.counts, 'held');
  // A campaign a worker has, or is about to have. The server refuses a second
  // attempt on one of these, so the screen does not offer it.
  const stillSending = ['queued', 'scheduled', 'running'].includes(campaign.status);
  const rows = [
    ['Sent', countOf(campaign.counts, 'sent'), 'positive'],
    ['Queued', countOf(campaign.counts, 'pending'), 'attention'],
    ['Skipped', countOf(campaign.counts, 'skipped'), 'info'],
    ['Failed', countOf(campaign.counts, 'failed'), 'risk'],
    ['Too many at once', countOf(campaign.counts, 'held'), 'attention'],
  ] as const;

  const plain = (text: string | null) =>
    (text ?? '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();

  return (
    <div>
      <SheetHeader>
        <SheetTitle className="font-semibold tracking-tight text-ink">{campaign.name}</SheetTitle>
        <SheetDescription className="text-[13px] tracking-tight text-ink-3">
          {campaign.channel} · {campaign.template_name || 'no template'}
          {campaign.template_name ? ` (${campaign.language_code})` : ''} ·{' '}
          {formatDateTime(campaign.created_at)}
        </SheetDescription>
      </SheetHeader>

      <div className="mt-5 grid grid-cols-4 gap-2">
        {rows.map(([label, value, tone]) => (
          <div key={label} className="rounded-md border border-line bg-panel-alt px-2 py-2">
            <p className="text-[11px] text-ink-3">{label}</p>
            <p className={`text-[16px] font-semibold ${tone === 'risk' && value > 0 ? 'text-risk' : 'text-ink'}`}>{value}</p>
          </div>
        ))}
      </div>
      <p className="mt-2 text-[12px] text-ink-3">
        {total} recipients in total, counted from the send, not the plan.
      </p>

      {held > 0 ? (
        <div className="mt-4 rounded-md border border-line p-3">
          <p className="text-[12px] text-ink-2">
            {held === 1
              ? 'One message was stopped by the per-minute limit.'
              : `${held} messages were stopped by the per-minute limit.`}
          </p>
          {stillSending ? (
            <p className="mt-1 text-[12px] text-ink-3">
              They can go out once this campaign has finished.
            </p>
          ) : canWrite ? (
            <Button
              className="mt-2"
              size="sm"
              onClick={() => resend.mutate(campaign.id)}
              disabled={resend.isPending}
            >
              {resend.isPending ? 'Sending…' : 'Send them again'}
            </Button>
          ) : (
            <p className="mt-1 text-[12px] text-ink-3">
              An admin or member can send them again.
            </p>
          )}
          {resend.isError ? (
            <p className="mt-2 text-[12px] text-risk">{campaignErrorMessage(resend.error)}</p>
          ) : null}
        </div>
      ) : null}

      {campaign.reasons.length ? (
        <div className="mt-4 rounded-md border border-line p-3">
          <p className="text-[12px] font-medium text-ink">Why they did not get it</p>
          <ul className="mt-1 space-y-0.5">
            {campaign.reasons.map((reason) => (
              <li key={reason.reason} className="flex items-baseline justify-between gap-3 text-[12px]">
                <span className="text-ink-2">{reason.reason}</span>
                <span className="font-medium text-ink">{reason.count}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {campaign.segment ? (
        <div className="mt-4 rounded-md border border-line p-3">
          <p className="text-[12px] font-medium text-ink">Segment: {campaign.segment.name}</p>
          <p className="mt-1 text-[12px] text-ink-3">
            {campaign.segment.definition.rules
              .map((r) => `${r.field} ${r.op.replace('_', ' ')} ${r.value ?? ''}`.trim())
              .join(` ${campaign.segment.definition.match} `)}
          </p>
        </div>
      ) : null}

      {campaign.delivered.length ? (
        <div className="mt-4">
          <p className="text-[12px] font-medium text-ink">
            What went out
            {campaign.delivered_total > campaign.delivered.length
              ? ` (first ${campaign.delivered.length} of ${campaign.delivered_total})`
              : ''}
          </p>
          <ul className="mt-2 space-y-2">
            {campaign.delivered.map((row, index) => (
              <li key={`${row.to}-${index}`} className="rounded-md border border-line px-3 py-2">
                <p className="text-[12px] font-medium text-ink">{row.name ?? row.to}</p>
                <p className="mt-1 text-[12px] text-ink-2">{plain(row.rendered)}</p>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {campaign.not_sent.length ? (
        <div className="mt-4">
          <p className="text-[12px] font-medium text-ink">
            Who did not get it, and why
            {campaign.not_sent_total > campaign.not_sent.length
              ? ` (first ${campaign.not_sent.length} of ${campaign.not_sent_total})`
              : ''}
          </p>
          <ul className="mt-2 divide-y divide-line rounded-md border border-line">
            {campaign.not_sent.map((row, index) => (
              <li key={`${row.to}-${index}`} className="flex items-start justify-between gap-3 px-3 py-2">
                <span className="text-[12px] text-ink-2">
                  {row.name ?? row.to}
                  {row.name && row.to ? <span className="text-ink-3"> · {row.to}</span> : null}
                </span>
                <span className="text-right text-[12px] text-ink-3">{row.reason ?? row.status}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
