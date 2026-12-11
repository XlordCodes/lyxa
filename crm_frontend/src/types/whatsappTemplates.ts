// src/types/whatsappTemplates.ts
/**
 * A WhatsApp template as the backend stores it.
 *
 * The status vocabulary is Meta's own, plus DRAFT for one written here and not
 * yet submitted. rejection_reason is Meta's sentence, kept verbatim: it is the
 * only part of a refusal a person can act on, so nothing rewrites it on the way
 * to the screen.
 */

export type TemplateStatus =
  | 'DRAFT'
  | 'PENDING'
  | 'APPROVED'
  | 'REJECTED'
  | 'PAUSED'
  | 'DISABLED';

export type TemplateCategory = 'MARKETING' | 'UTILITY' | 'AUTHENTICATION';

export interface TemplateComponent {
  type: 'HEADER' | 'BODY' | 'FOOTER' | 'BUTTONS';
  text?: string;
  example?: { body_text?: string[][] };
  [key: string]: unknown;
}

export interface WhatsAppTemplate {
  id: number;
  name: string;
  language: string;
  category: TemplateCategory;
  status: TemplateStatus;
  components: TemplateComponent[];
  meta_template_id: string | null;
  rejection_reason: string | null;
  submitted_at: string | null;
  last_synced_at: string | null;
}

export interface WhatsAppTemplateCreate {
  name: string;
  language: string;
  category: TemplateCategory;
  components: TemplateComponent[];
}

export interface TemplateSyncResult {
  checked: number;
  updated: number;
}
