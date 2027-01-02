--
-- PostgreSQL database dump
--

--
-- Name: pg_trgm; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_trgm WITH SCHEMA public;

--
-- Name: EXTENSION pg_trgm; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_trgm IS 'text similarity measurement and index searching based on trigrams';

--
-- Name: vector; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

--
-- Name: EXTENSION vector; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION vector IS 'vector data type and ivfflat and hnsw access methods';

--
-- Name: invoice_history_capture(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.invoice_history_capture() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        DECLARE
            v_tenant INTEGER;
            v_invoice INTEGER;
            v_entity VARCHAR(16);
            v_entity_id INTEGER;
            v_action VARCHAR(16);
            v_before JSONB;
            v_after JSONB;
            v_actor INTEGER;
        BEGIN
            v_actor := NULLIF(current_setting('app.current_user_id', true), '')::int;

            IF TG_TABLE_NAME = 'invoices' THEN
                v_entity := 'invoice';
                v_invoice := COALESCE(NEW.id, OLD.id);
                v_entity_id := v_invoice;
                v_tenant := COALESCE(NEW.tenant_id, OLD.tenant_id);
                v_action := CASE TG_OP WHEN 'INSERT' THEN 'created' WHEN 'UPDATE' THEN 'updated' ELSE 'deleted' END;
                v_before := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE jsonb_build_object(
                    'total_amount', OLD.total_amount::text, 'currency', OLD.currency, 'status', OLD.status,
                    'subtotal', OLD.subtotal::text, 'tax_total', OLD.tax_total::text, 'tax_treatment', OLD.tax_treatment,
                    'place_of_supply_state_code', OLD.place_of_supply_state_code,
                    'invoice_number', OLD.invoice_number, 'recipient_gstin', OLD.recipient_gstin,
                    'due_date', OLD.due_date, 'cancelled_at', OLD.cancelled_at, 'void_reason', OLD.void_reason
                ) END;
                v_after := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE jsonb_build_object(
                    'total_amount', NEW.total_amount::text, 'currency', NEW.currency, 'status', NEW.status,
                    'subtotal', NEW.subtotal::text, 'tax_total', NEW.tax_total::text, 'tax_treatment', NEW.tax_treatment,
                    'place_of_supply_state_code', NEW.place_of_supply_state_code,
                    'invoice_number', NEW.invoice_number, 'recipient_gstin', NEW.recipient_gstin,
                    'due_date', NEW.due_date, 'cancelled_at', NEW.cancelled_at, 'void_reason', NEW.void_reason
                ) END;
                -- An update that changed none of the money fields is not a money change.
                IF TG_OP = 'UPDATE' AND v_before = v_after THEN
                    RETURN NULL;
                END IF;

            ELSIF TG_TABLE_NAME = 'invoice_items' THEN
                v_entity := 'invoice_item';
                v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
                v_entity_id := COALESCE(NEW.id, OLD.id);
                -- A line item has no tenant of its own: its policy asks the invoice.
                SELECT tenant_id INTO v_tenant FROM invoices WHERE id = v_invoice;
                v_action := CASE TG_OP WHEN 'INSERT' THEN 'created' WHEN 'UPDATE' THEN 'updated' ELSE 'deleted' END;
                v_before := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE jsonb_build_object(
                    'description', OLD.description, 'quantity', OLD.quantity::text, 'unit_price', OLD.unit_price::text,
                    'taxable_value', OLD.taxable_value::text, 'tax_rate_bp', OLD.tax_rate_bp,
                    'cgst_amount', OLD.cgst_amount::text, 'sgst_amount', OLD.sgst_amount::text, 'igst_amount', OLD.igst_amount::text
                ) END;
                v_after := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE jsonb_build_object(
                    'description', NEW.description, 'quantity', NEW.quantity::text, 'unit_price', NEW.unit_price::text,
                    'taxable_value', NEW.taxable_value::text, 'tax_rate_bp', NEW.tax_rate_bp,
                    'cgst_amount', NEW.cgst_amount::text, 'sgst_amount', NEW.sgst_amount::text, 'igst_amount', NEW.igst_amount::text
                ) END;

            ELSE  -- payments
                v_entity := 'payment';
                v_invoice := COALESCE(NEW.invoice_id, OLD.invoice_id);
                v_entity_id := COALESCE(NEW.id, OLD.id);
                v_tenant := COALESCE(NEW.tenant_id, OLD.tenant_id);
                IF v_tenant IS NULL THEN
                    SELECT tenant_id INTO v_tenant FROM invoices WHERE id = v_invoice;
                END IF;
                v_action := CASE TG_OP WHEN 'INSERT' THEN 'created' WHEN 'UPDATE' THEN 'updated' ELSE 'deleted' END;
                v_before := CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE (to_jsonb(OLD) - 'created_at') || jsonb_build_object('amount', OLD.amount::text) END;
                v_after := CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE (to_jsonb(NEW) - 'created_at') || jsonb_build_object('amount', NEW.amount::text) END;
            END IF;

            INSERT INTO invoice_history
                (tenant_id, invoice_id, entity, entity_id, action, changed_by, before, after)
            VALUES (v_tenant, v_invoice, v_entity, v_entity_id, v_action, v_actor, v_before, v_after);
            RETURN NULL;
        END;
        $$;

--
-- Name: invoice_history_is_append_only(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.invoice_history_is_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
            RAISE EXCEPTION 'invoice_history is append only: % refused', TG_OP;
        END;
        $$;

--
-- Name: lead_provenance_is_append_only(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.lead_provenance_is_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
            RAISE EXCEPTION 'lead_provenance is append only: % refused', TG_OP;
        END;
        $$;

--
-- Name: legal_acceptances_is_append_only(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.legal_acceptances_is_append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
        BEGIN
            RAISE EXCEPTION 'legal_acceptances is append only: % refused', TG_OP;
        END;
        $$;

--
-- Name: seed_deal_stages(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.seed_deal_stages() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    AS $$
        BEGIN
            INSERT INTO deal_stages (tenant_id, name, position, probability, is_won, is_closed)
            VALUES
                (NEW.id, 'new', 0, 10, false, false),
                (NEW.id, 'qualified', 1, 30, false, false),
                (NEW.id, 'proposal', 2, 50, false, false),
                (NEW.id, 'negotiation', 3, 70, false, false),
                (NEW.id, 'won', 4, 100, true, true),
                (NEW.id, 'lost', 5, 0, false, true)
            ON CONFLICT (tenant_id, name) DO NOTHING;
            RETURN NEW;
        END;
        $$;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: activities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.activities (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    channel character varying(32) NOT NULL,
    direction character varying(16) DEFAULT 'inbound'::character varying NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    subject character varying(500),
    body text NOT NULL,
    participants jsonb,
    thread_key character varying(255),
    external_id character varying(255),
    contact_id integer,
    lead_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    deal_id integer
);

ALTER TABLE ONLY public.activities FORCE ROW LEVEL SECURITY;

--
-- Name: activities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.activities_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: activities_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.activities_id_seq OWNED BY public.activities.id;

--
-- Name: activity_feed; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.activity_feed (
    id integer NOT NULL,
    user_id integer,
    message character varying NOT NULL,
    category character varying,
    created_at timestamp with time zone DEFAULT now(),
    tenant_id integer NOT NULL
);

ALTER TABLE ONLY public.activity_feed FORCE ROW LEVEL SECURITY;

--
-- Name: activity_feed_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.activity_feed_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: activity_feed_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.activity_feed_id_seq OWNED BY public.activity_feed.id;

--
-- Name: ai_calls; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ai_calls (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    user_id integer,
    question text,
    function_name character varying(64),
    arguments jsonb,
    row_count integer,
    outcome character varying(32) NOT NULL,
    model character varying(64),
    error text,
    latency_ms integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    conversation_id character varying(64),
    expires_at timestamp with time zone,
    personal_expired_at timestamp with time zone,
    prompt_tokens integer,
    completion_tokens integer,
    cost_paise integer
);

ALTER TABLE ONLY public.ai_calls FORCE ROW LEVEL SECURITY;

--
-- Name: ai_calls_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ai_calls_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ai_calls_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ai_calls_id_seq OWNED BY public.ai_calls.id;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);

--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_logs (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    actor_id integer,
    entity character varying NOT NULL,
    entity_id integer,
    action character varying NOT NULL,
    changes json,
    meta json,
    created_at timestamp with time zone DEFAULT now(),
    actor_email character varying(320)
);

ALTER TABLE ONLY public.audit_logs FORCE ROW LEVEL SECURITY;

--
-- Name: audit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.audit_logs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: audit_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.audit_logs_id_seq OWNED BY public.audit_logs.id;

--
-- Name: automation_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.automation_runs (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    automation_id integer NOT NULL,
    subject_type character varying(20) NOT NULL,
    subject_id integer NOT NULL,
    due_at timestamp with time zone NOT NULL,
    state character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    reason character varying(300),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    ran_at timestamp with time zone,
    CONSTRAINT ck_automation_runs_state CHECK (((state)::text = ANY ((ARRAY['pending'::character varying, 'done'::character varying, 'skipped'::character varying, 'failed'::character varying])::text[])))
);

ALTER TABLE ONLY public.automation_runs FORCE ROW LEVEL SECURITY;

--
-- Name: automation_runs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.automation_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: automation_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.automation_runs_id_seq OWNED BY public.automation_runs.id;

--
-- Name: automations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.automations (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(120) NOT NULL,
    trigger character varying(40) NOT NULL,
    wait_minutes integer DEFAULT 0 NOT NULL,
    action character varying(40) NOT NULL,
    channel character varying(20),
    template_id integer,
    task_title character varying(200),
    enabled boolean DEFAULT false NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_automations_wait CHECK ((wait_minutes >= 0))
);

ALTER TABLE ONLY public.automations FORCE ROW LEVEL SECURITY;

--
-- Name: automations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.automations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: automations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.automations_id_seq OWNED BY public.automations.id;

--
-- Name: bulk_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bulk_jobs (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    template_name character varying NOT NULL,
    language_code character varying,
    channel character varying,
    email_subject character varying,
    email_body text,
    status character varying,
    scheduled_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    completed_at timestamp with time zone,
    components json,
    name character varying(160),
    segment_id integer,
    personalisation json,
    created_by integer,
    queued_at timestamp with time zone,
    last_error text,
    last_progress_at timestamp with time zone
);

ALTER TABLE ONLY public.bulk_jobs FORCE ROW LEVEL SECURITY;

--
-- Name: bulk_jobs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.bulk_jobs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: bulk_jobs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.bulk_jobs_id_seq OWNED BY public.bulk_jobs.id;

--
-- Name: bulk_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bulk_messages (
    id integer NOT NULL,
    job_id integer NOT NULL,
    to_number character varying NOT NULL,
    status character varying,
    whatsapp_message_id character varying,
    attempts integer,
    last_error text,
    contact_id integer,
    rendered text,
    tenant_id integer NOT NULL
);

ALTER TABLE ONLY public.bulk_messages FORCE ROW LEVEL SECURITY;

--
-- Name: bulk_messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.bulk_messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: bulk_messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.bulk_messages_id_seq OWNED BY public.bulk_messages.id;

--
-- Name: chat_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.chat_messages (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    conversation_id integer,
    message_id character varying,
    from_number character varying,
    text text,
    message_type character varying,
    language character varying,
    intent character varying,
    sentiment character varying,
    created_at timestamp with time zone,
    basis character varying(32),
    basis_at timestamp with time zone
);

ALTER TABLE ONLY public.chat_messages FORCE ROW LEVEL SECURITY;

--
-- Name: chat_messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.chat_messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: chat_messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.chat_messages_id_seq OWNED BY public.chat_messages.id;

--
-- Name: companies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.companies (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(200) NOT NULL,
    domain character varying(200),
    website character varying(300),
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone,
    deleted_at timestamp with time zone,
    merged_into_id integer
);

ALTER TABLE ONLY public.companies FORCE ROW LEVEL SECURITY;

--
-- Name: companies_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.companies_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: companies_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.companies_id_seq OWNED BY public.companies.id;

--
-- Name: consent_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.consent_events (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    contact_id integer,
    channel character varying(16) NOT NULL,
    purpose character varying(16) NOT NULL,
    action character varying(16) NOT NULL,
    basis character varying(32),
    wording text,
    actor_id integer,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    source character varying(32),
    CONSTRAINT ck_consent_events_action CHECK (((action)::text = ANY ((ARRAY['granted'::character varying, 'revoked'::character varying])::text[]))),
    CONSTRAINT ck_consent_events_channel CHECK (((channel)::text = ANY ((ARRAY['whatsapp'::character varying, 'email'::character varying, 'sms'::character varying])::text[]))),
    CONSTRAINT ck_consent_events_purpose CHECK (((purpose)::text = ANY ((ARRAY['enquiry'::character varying, 'service'::character varying, 'marketing'::character varying])::text[]))),
    CONSTRAINT ck_consent_events_source CHECK (((source IS NULL) OR ((source)::text = ANY ((ARRAY['inbound'::character varying, 'website'::character varying, 'in_person'::character varying, 'import'::character varying, 'other'::character varying])::text[]))))
);

ALTER TABLE ONLY public.consent_events FORCE ROW LEVEL SECURITY;

--
-- Name: consent_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.consent_events_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: consent_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.consent_events_id_seq OWNED BY public.consent_events.id;

--
-- Name: contact_companies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.contact_companies (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    contact_id integer NOT NULL,
    company_id integer NOT NULL,
    title character varying(120),
    is_primary boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.contact_companies FORCE ROW LEVEL SECURITY;

--
-- Name: contact_companies_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.contact_companies_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: contact_companies_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.contact_companies_id_seq OWNED BY public.contact_companies.id;

--
-- Name: contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.contacts (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying NOT NULL,
    email character varying,
    phone character varying,
    custom_fields json,
    national_id character varying,
    created_at timestamp with time zone DEFAULT now(),
    owner_id integer,
    source character varying(32),
    gstin character varying(15),
    billing_state_code character varying(2),
    billing_address text,
    shipping_state_code character varying(2),
    shipping_address text,
    whatsapp_state character varying(16),
    whatsapp_checked_at timestamp with time zone,
    deleted_at timestamp with time zone,
    merged_into_id integer,
    portal_version integer DEFAULT 0 NOT NULL
);

ALTER TABLE ONLY public.contacts FORCE ROW LEVEL SECURITY;

--
-- Name: contacts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.contacts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: contacts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.contacts_id_seq OWNED BY public.contacts.id;

--
-- Name: conversation_merges; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversation_merges (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    customer_number character varying NOT NULL,
    kept_conversation_id integer NOT NULL,
    merged_conversation_id integer NOT NULL,
    message_ids integer[] NOT NULL,
    kept_last_message_at timestamp with time zone,
    merged_created_at timestamp with time zone,
    merged_last_message_at timestamp with time zone,
    merged_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.conversation_merges FORCE ROW LEVEL SECURITY;

--
-- Name: conversation_merges_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.conversation_merges_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: conversation_merges_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.conversation_merges_id_seq OWNED BY public.conversation_merges.id;

--
-- Name: conversations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.conversations (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    customer_number character varying,
    created_at timestamp with time zone DEFAULT now(),
    last_message_at timestamp with time zone,
    assigned_user_id integer
);

ALTER TABLE ONLY public.conversations FORCE ROW LEVEL SECURITY;

--
-- Name: conversations_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.conversations_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: conversations_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.conversations_id_seq OWNED BY public.conversations.id;

--
-- Name: credit_notes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.credit_notes (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    invoice_id integer NOT NULL,
    number character varying(64) NOT NULL,
    amount numeric(10,2) NOT NULL,
    currency character varying(3) NOT NULL,
    reason character varying(200) NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now()
);

ALTER TABLE ONLY public.credit_notes FORCE ROW LEVEL SECURITY;

--
-- Name: credit_notes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.credit_notes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: credit_notes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.credit_notes_id_seq OWNED BY public.credit_notes.id;

--
-- Name: custom_field_definitions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.custom_field_definitions (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    entity character varying(16) NOT NULL,
    key character varying(64) NOT NULL,
    label character varying(120) NOT NULL,
    field_type character varying(16) NOT NULL,
    options jsonb,
    required boolean DEFAULT false NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);

ALTER TABLE ONLY public.custom_field_definitions FORCE ROW LEVEL SECURITY;

--
-- Name: custom_field_definitions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.custom_field_definitions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: custom_field_definitions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.custom_field_definitions_id_seq OWNED BY public.custom_field_definitions.id;

--
-- Name: deal_attachments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.deal_attachments (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    deal_id integer NOT NULL,
    file_id integer NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.deal_attachments FORCE ROW LEVEL SECURITY;

--
-- Name: deal_attachments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.deal_attachments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: deal_attachments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.deal_attachments_id_seq OWNED BY public.deal_attachments.id;

--
-- Name: deal_stages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.deal_stages (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(60) NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    probability smallint,
    is_won boolean DEFAULT false NOT NULL,
    is_closed boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT ck_deal_stages_position CHECK (("position" >= 0)),
    CONSTRAINT ck_deal_stages_probability_is_a_percentage CHECK (((probability IS NULL) OR ((probability >= 0) AND (probability <= 100)))),
    CONSTRAINT ck_deal_stages_won_is_closed CHECK (((NOT is_won) OR is_closed))
);

ALTER TABLE ONLY public.deal_stages FORCE ROW LEVEL SECURITY;

--
-- Name: deal_stages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.deal_stages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: deal_stages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.deal_stages_id_seq OWNED BY public.deal_stages.id;

--
-- Name: deals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.deals (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    lead_id integer,
    value_cents bigint NOT NULL,
    seller_id integer,
    created_at timestamp with time zone DEFAULT now(),
    converted_from_lead boolean DEFAULT false NOT NULL,
    contact_id integer,
    expected_close_date date,
    probability smallint,
    lost_reason character varying(200),
    stage_id integer NOT NULL,
    currency character varying(3) DEFAULT 'INR'::character varying NOT NULL,
    closed_at timestamp with time zone,
    CONSTRAINT ck_deals_has_an_owner CHECK (((lead_id IS NOT NULL) OR (contact_id IS NOT NULL))),
    CONSTRAINT ck_deals_probability_is_a_percentage CHECK (((probability IS NULL) OR ((probability >= 0) AND (probability <= 100))))
);

ALTER TABLE ONLY public.deals FORCE ROW LEVEL SECURITY;

--
-- Name: deals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.deals_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: deals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.deals_id_seq OWNED BY public.deals.id;

--
-- Name: email_queue; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_queue (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    to_email character varying NOT NULL,
    subject character varying NOT NULL,
    template_name character varying NOT NULL,
    context json,
    status character varying,
    attempts integer,
    last_error text,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone
);

ALTER TABLE ONLY public.email_queue FORCE ROW LEVEL SECURITY;

--
-- Name: email_queue_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.email_queue_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: email_queue_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.email_queue_id_seq OWNED BY public.email_queue.id;

--
-- Name: email_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_templates (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying NOT NULL,
    subject character varying NOT NULL,
    body_html text NOT NULL,
    created_at timestamp with time zone DEFAULT now()
);

ALTER TABLE ONLY public.email_templates FORCE ROW LEVEL SECURITY;

--
-- Name: email_templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.email_templates_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: email_templates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.email_templates_id_seq OWNED BY public.email_templates.id;

--
-- Name: embeddings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.embeddings (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    source_type character varying(32) NOT NULL,
    source_id integer NOT NULL,
    model character varying(64) NOT NULL,
    dims integer NOT NULL,
    embedding public.vector(1536) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.embeddings FORCE ROW LEVEL SECURITY;

--
-- Name: embeddings_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.embeddings_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: embeddings_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.embeddings_id_seq OWNED BY public.embeddings.id;

--
-- Name: export_jobs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.export_jobs (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    kind character varying(24) NOT NULL,
    status character varying(16) DEFAULT 'queued'::character varying NOT NULL,
    requested_by integer,
    filters json,
    row_count integer,
    truncated boolean DEFAULT false NOT NULL,
    stored_name character varying(64),
    byte_size integer,
    error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    started_at timestamp with time zone,
    finished_at timestamp with time zone,
    expires_at timestamp with time zone
);

ALTER TABLE ONLY public.export_jobs FORCE ROW LEVEL SECURITY;

--
-- Name: export_jobs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.export_jobs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: export_jobs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.export_jobs_id_seq OWNED BY public.export_jobs.id;

--
-- Name: followup_dismissals; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.followup_dismissals (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    kind character varying(32) NOT NULL,
    conversation_id integer NOT NULL,
    dismissed_until timestamp with time zone NOT NULL,
    dismissed_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.followup_dismissals FORCE ROW LEVEL SECURITY;

--
-- Name: followup_dismissals_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.followup_dismissals_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: followup_dismissals_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.followup_dismissals_id_seq OWNED BY public.followup_dismissals.id;

--
-- Name: idempotency_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.idempotency_keys (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    key character varying(128) NOT NULL,
    endpoint character varying(128) NOT NULL,
    request_hash character varying(64) NOT NULL,
    status_code integer DEFAULT 0 NOT NULL,
    response json,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.idempotency_keys FORCE ROW LEVEL SECURITY;

--
-- Name: idempotency_keys_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.idempotency_keys_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: idempotency_keys_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.idempotency_keys_id_seq OWNED BY public.idempotency_keys.id;

--
-- Name: ingest_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ingest_keys (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    label character varying(120) NOT NULL,
    prefix character varying(16) NOT NULL,
    key_hash character varying(64) NOT NULL,
    feed_url character varying(1000),
    feed_last_polled_at timestamp with time zone,
    feed_last_error character varying(300),
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_used_at timestamp with time zone,
    revoked_at timestamp with time zone
);

ALTER TABLE ONLY public.ingest_keys FORCE ROW LEVEL SECURITY;

--
-- Name: ingest_keys_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ingest_keys_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ingest_keys_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ingest_keys_id_seq OWNED BY public.ingest_keys.id;

--
-- Name: invites; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invites (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    email character varying(320) NOT NULL,
    role_id integer NOT NULL,
    token_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.invites FORCE ROW LEVEL SECURITY;

--
-- Name: invites_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invites_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invites_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invites_id_seq OWNED BY public.invites.id;

--
-- Name: invoice_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoice_history (
    id bigint NOT NULL,
    tenant_id integer NOT NULL,
    invoice_id integer NOT NULL,
    entity character varying(16) NOT NULL,
    entity_id integer,
    action character varying(16) NOT NULL,
    changed_by integer,
    changed_at timestamp with time zone DEFAULT now() NOT NULL,
    before jsonb,
    after jsonb
);

ALTER TABLE ONLY public.invoice_history FORCE ROW LEVEL SECURITY;

--
-- Name: invoice_history_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoice_history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoice_history_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoice_history_id_seq OWNED BY public.invoice_history.id;

--
-- Name: invoice_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoice_items (
    id integer NOT NULL,
    invoice_id integer NOT NULL,
    description character varying NOT NULL,
    quantity numeric(12,3),
    unit_price numeric(10,2) NOT NULL,
    hsn_sac character varying(8),
    unit character varying(16),
    taxable_value numeric(12,2),
    tax_rate_bp integer,
    cgst_amount numeric(12,2),
    sgst_amount numeric(12,2),
    igst_amount numeric(12,2),
    tenant_id integer NOT NULL,
    price_book_item_id integer
);

ALTER TABLE ONLY public.invoice_items FORCE ROW LEVEL SECURITY;

--
-- Name: invoice_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoice_items_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoice_items_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoice_items_id_seq OWNED BY public.invoice_items.id;

--
-- Name: invoice_reminders; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoice_reminders (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    invoice_id integer NOT NULL,
    contact_id integer NOT NULL,
    step integer NOT NULL,
    due_on date NOT NULL,
    channel character varying(16) DEFAULT 'email'::character varying NOT NULL,
    status character varying(16) NOT NULL,
    reason text,
    to_email character varying(320),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    claimed_at timestamp with time zone,
    sent_at timestamp with time zone,
    CONSTRAINT ck_invoice_reminders_status CHECK (((status)::text = ANY ((ARRAY['claimed'::character varying, 'sent'::character varying, 'failed'::character varying, 'skipped'::character varying])::text[])))
);

ALTER TABLE ONLY public.invoice_reminders FORCE ROW LEVEL SECURITY;

--
-- Name: invoice_reminders_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoice_reminders_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoice_reminders_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoice_reminders_id_seq OWNED BY public.invoice_reminders.id;

--
-- Name: invoice_schedule_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoice_schedule_items (
    id integer NOT NULL,
    schedule_id integer NOT NULL,
    description character varying NOT NULL,
    quantity numeric(12,3) DEFAULT 1 NOT NULL,
    unit_price numeric(10,2) NOT NULL,
    hsn_sac character varying(8),
    unit character varying(16),
    tax_rate_bp integer DEFAULT 0 NOT NULL,
    tenant_id integer NOT NULL
);

ALTER TABLE ONLY public.invoice_schedule_items FORCE ROW LEVEL SECURITY;

--
-- Name: invoice_schedule_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoice_schedule_items_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoice_schedule_items_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoice_schedule_items_id_seq OWNED BY public.invoice_schedule_items.id;

--
-- Name: invoice_schedule_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoice_schedule_runs (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    schedule_id integer NOT NULL,
    run_on date NOT NULL,
    status character varying(16) NOT NULL,
    invoice_id integer,
    detail text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_invoice_schedule_runs_status CHECK (((status)::text = ANY ((ARRAY['issued'::character varying, 'failed'::character varying, 'skipped'::character varying])::text[])))
);

ALTER TABLE ONLY public.invoice_schedule_runs FORCE ROW LEVEL SECURITY;

--
-- Name: invoice_schedule_runs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoice_schedule_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoice_schedule_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoice_schedule_runs_id_seq OWNED BY public.invoice_schedule_runs.id;

--
-- Name: invoice_schedules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoice_schedules (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(200) NOT NULL,
    contact_id integer NOT NULL,
    frequency character varying(16) NOT NULL,
    interval_count integer DEFAULT 1 NOT NULL,
    start_on date NOT NULL,
    next_run_on date NOT NULL,
    end_on date,
    due_in_days integer DEFAULT 15 NOT NULL,
    send_email boolean DEFAULT false NOT NULL,
    status character varying(16) DEFAULT 'active'::character varying NOT NULL,
    last_error text,
    last_run_at timestamp with time zone,
    last_invoice_id integer,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone,
    CONSTRAINT ck_invoice_schedules_due_days CHECK ((due_in_days >= 0)),
    CONSTRAINT ck_invoice_schedules_frequency CHECK (((frequency)::text = ANY ((ARRAY['weekly'::character varying, 'monthly'::character varying, 'quarterly'::character varying, 'yearly'::character varying])::text[]))),
    CONSTRAINT ck_invoice_schedules_interval CHECK ((interval_count >= 1)),
    CONSTRAINT ck_invoice_schedules_status CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'paused'::character varying, 'ended'::character varying])::text[])))
);

ALTER TABLE ONLY public.invoice_schedules FORCE ROW LEVEL SECURITY;

--
-- Name: invoice_schedules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoice_schedules_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoice_schedules_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoice_schedules_id_seq OWNED BY public.invoice_schedules.id;

--
-- Name: invoices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.invoices (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    contact_id integer,
    total_amount numeric(10,2) NOT NULL,
    currency character varying(3),
    status character varying,
    due_date timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone,
    last_email_status character varying,
    last_email_error text,
    last_emailed_at timestamp with time zone,
    document_file_id integer,
    document_issuer character varying(120),
    document_number character varying(64),
    document_date date,
    invoice_number character varying(16),
    financial_year character varying(7),
    issued_at timestamp with time zone,
    place_of_supply_state_code character varying(2),
    place_of_supply_state_name character varying(80),
    tax_treatment character varying(16),
    reverse_charge boolean DEFAULT false NOT NULL,
    subtotal numeric(12,2),
    tax_total numeric(12,2),
    recipient_name character varying(160),
    recipient_gstin character varying(15),
    recipient_state_code character varying(2),
    recipient_address text,
    delivery_state_code character varying(2),
    delivery_address text,
    cancelled_at timestamp with time zone,
    void_reason character varying(200),
    chase_stopped_at timestamp with time zone,
    issuer_name character varying(160),
    issuer_gstin character varying(15),
    issuer_state_code character varying(2),
    issuer_address text,
    pay_link_version integer DEFAULT 0 NOT NULL
);

ALTER TABLE ONLY public.invoices FORCE ROW LEVEL SECURITY;

--
-- Name: invoices_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.invoices_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: invoices_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.invoices_id_seq OWNED BY public.invoices.id;

--
-- Name: lead_capture_forms; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_capture_forms (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    token character varying(64) NOT NULL,
    label character varying(120) DEFAULT 'Website form'::character varying NOT NULL,
    enabled boolean DEFAULT false NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.lead_capture_forms FORCE ROW LEVEL SECURITY;

--
-- Name: lead_capture_forms_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.lead_capture_forms_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: lead_capture_forms_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.lead_capture_forms_id_seq OWNED BY public.lead_capture_forms.id;

--
-- Name: lead_provenance; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.lead_provenance (
    id bigint NOT NULL,
    tenant_id integer NOT NULL,
    lead_id integer NOT NULL,
    source character varying(32) NOT NULL,
    source_file character varying(255),
    source_line integer,
    consent_basis character varying(32) NOT NULL,
    imported_by integer,
    imported_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_lead_provenance_basis CHECK (((consent_basis)::text = ANY ((ARRAY['customer_provided'::character varying, 'existing_relationship'::character varying, 'shared_list'::character varying])::text[]))),
    CONSTRAINT ck_lead_provenance_source CHECK (((source)::text = ANY ((ARRAY['csv_import'::character varying, 'manual'::character varying, 'api'::character varying, 'web_form'::character varying, 'webhook'::character varying])::text[])))
);

ALTER TABLE ONLY public.lead_provenance FORCE ROW LEVEL SECURITY;

--
-- Name: lead_provenance_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.lead_provenance_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: lead_provenance_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.lead_provenance_id_seq OWNED BY public.lead_provenance.id;

--
-- Name: leads; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.leads (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying NOT NULL,
    email character varying,
    phone character varying,
    status character varying DEFAULT 'new'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    owner_id integer,
    contact_id integer
);

ALTER TABLE ONLY public.leads FORCE ROW LEVEL SECURITY;

--
-- Name: leads_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.leads_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: leads_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.leads_id_seq OWNED BY public.leads.id;

--
-- Name: ledger_entries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.ledger_entries (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    transaction_type character varying NOT NULL,
    amount numeric(10,2) NOT NULL,
    description character varying NOT NULL,
    reference_entity character varying,
    reference_id integer,
    created_at timestamp with time zone DEFAULT now(),
    account character varying(16)
);

ALTER TABLE ONLY public.ledger_entries FORCE ROW LEVEL SECURITY;

--
-- Name: ledger_entries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.ledger_entries_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: ledger_entries_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.ledger_entries_id_seq OWNED BY public.ledger_entries.id;

--
-- Name: legal_acceptances; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.legal_acceptances (
    id bigint NOT NULL,
    tenant_id integer NOT NULL,
    user_id integer NOT NULL,
    document character varying(16) NOT NULL,
    version character varying(64) NOT NULL,
    published boolean DEFAULT false NOT NULL,
    accepted_at timestamp with time zone DEFAULT now() NOT NULL,
    ip_address character varying(45),
    user_agent character varying(255),
    CONSTRAINT ck_legal_document CHECK (((document)::text = ANY ((ARRAY['terms'::character varying, 'privacy'::character varying])::text[])))
);

ALTER TABLE ONLY public.legal_acceptances FORCE ROW LEVEL SECURITY;

--
-- Name: legal_acceptances_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.legal_acceptances_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: legal_acceptances_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.legal_acceptances_id_seq OWNED BY public.legal_acceptances.id;

--
-- Name: mailbox_connections; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mailbox_connections (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    provider character varying(20) NOT NULL,
    address character varying(320) NOT NULL,
    access_token_enc text NOT NULL,
    refresh_token_enc text,
    scopes character varying(500),
    status character varying(20) DEFAULT 'connected'::character varying NOT NULL,
    last_synced_at timestamp with time zone,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    expires_at timestamp with time zone,
    last_error character varying(200)
);

ALTER TABLE ONLY public.mailbox_connections FORCE ROW LEVEL SECURITY;

--
-- Name: mailbox_connections_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mailbox_connections_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: mailbox_connections_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mailbox_connections_id_seq OWNED BY public.mailbox_connections.id;

--
-- Name: mailbox_oauth_states; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mailbox_oauth_states (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    provider character varying(20) NOT NULL,
    state_hash character varying(64) NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone
);

ALTER TABLE ONLY public.mailbox_oauth_states FORCE ROW LEVEL SECURITY;

--
-- Name: mailbox_oauth_states_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mailbox_oauth_states_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: mailbox_oauth_states_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mailbox_oauth_states_id_seq OWNED BY public.mailbox_oauth_states.id;

--
-- Name: message_media; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.message_media (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    message_id integer NOT NULL,
    wamid character varying(200) NOT NULL,
    provider_media_id character varying(200),
    kind character varying(16) NOT NULL,
    mime_type character varying(100),
    byte_size integer,
    filename character varying(200),
    storage_key character varying(200),
    state character varying(16) DEFAULT 'pending'::character varying NOT NULL,
    detail text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.message_media FORCE ROW LEVEL SECURITY;

--
-- Name: message_media_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.message_media_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: message_media_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.message_media_id_seq OWNED BY public.message_media.id;

--
-- Name: message_status; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.message_status (
    id integer NOT NULL,
    message_id integer NOT NULL,
    wa_status character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now(),
    last_error character varying
);

ALTER TABLE ONLY public.message_status FORCE ROW LEVEL SECURITY;

--
-- Name: message_status_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.message_status_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: message_status_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.message_status_id_seq OWNED BY public.message_status.id;

--
-- Name: message_tombstones; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.message_tombstones (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    wamid character varying(200) NOT NULL,
    message_type character varying(16),
    deleted_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_by integer
);

ALTER TABLE ONLY public.message_tombstones FORCE ROW LEVEL SECURITY;

--
-- Name: message_tombstones_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.message_tombstones_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: message_tombstones_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.message_tombstones_id_seq OWNED BY public.message_tombstones.id;

--
-- Name: messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.messages (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    message_id character varying,
    from_number character varying,
    to_number character varying,
    text text,
    message_type character varying,
    payload json,
    created_at timestamp with time zone DEFAULT now(),
    contact_id integer
);

ALTER TABLE ONLY public.messages FORCE ROW LEVEL SECURITY;

--
-- Name: messages_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.messages_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: messages_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.messages_id_seq OWNED BY public.messages.id;

--
-- Name: mfa_recovery_codes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.mfa_recovery_codes (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    user_id integer NOT NULL,
    code_hash character varying(64) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    used_at timestamp with time zone
);

ALTER TABLE ONLY public.mfa_recovery_codes FORCE ROW LEVEL SECURITY;

--
-- Name: mfa_recovery_codes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.mfa_recovery_codes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: mfa_recovery_codes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.mfa_recovery_codes_id_seq OWNED BY public.mfa_recovery_codes.id;

--
-- Name: notifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notifications (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    user_id integer NOT NULL,
    kind character varying(48) NOT NULL,
    title character varying(160) NOT NULL,
    body text,
    link character varying(255),
    read_at timestamp with time zone,
    dedupe_key character varying(160),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.notifications FORCE ROW LEVEL SECURITY;

--
-- Name: notifications_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.notifications_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: notifications_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.notifications_id_seq OWNED BY public.notifications.id;

--
-- Name: page_views; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.page_views (
    id bigint NOT NULL,
    tenant_id integer NOT NULL,
    visitor_id character varying(64) NOT NULL,
    path character varying(512) NOT NULL,
    lead_id integer,
    contact_id integer,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.page_views FORCE ROW LEVEL SECURITY;

--
-- Name: page_views_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.page_views_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: page_views_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.page_views_id_seq OWNED BY public.page_views.id;

--
-- Name: password_resets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.password_resets (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    user_id integer NOT NULL,
    token_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    requested_ip character varying(64),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.password_resets FORCE ROW LEVEL SECURITY;

--
-- Name: password_resets_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.password_resets_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: password_resets_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.password_resets_id_seq OWNED BY public.password_resets.id;

--
-- Name: payments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payments (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    invoice_id integer NOT NULL,
    amount numeric(10,2) NOT NULL,
    method character varying,
    reference_id character varying,
    payment_date timestamp with time zone DEFAULT now()
);

ALTER TABLE ONLY public.payments FORCE ROW LEVEL SECURITY;

--
-- Name: payments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.payments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: payments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.payments_id_seq OWNED BY public.payments.id;

--
-- Name: platform_access_log; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_access_log (
    id integer NOT NULL,
    owner_id integer NOT NULL,
    subject_tenant_id integer,
    action character varying(32) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: platform_access_log_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.platform_access_log_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: platform_access_log_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.platform_access_log_id_seq OWNED BY public.platform_access_log.id;

--
-- Name: platform_owners; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_owners (
    id integer NOT NULL,
    user_id integer NOT NULL,
    note character varying(200),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

--
-- Name: platform_owners_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.platform_owners_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: platform_owners_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.platform_owners_id_seq OWNED BY public.platform_owners.id;

--
-- Name: platform_support_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.platform_support_sessions (
    id integer NOT NULL,
    owner_id integer NOT NULL,
    subject_tenant_id integer NOT NULL,
    reason character varying(200) NOT NULL,
    opened_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    closed_at timestamp with time zone
);

--
-- Name: platform_support_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.platform_support_sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: platform_support_sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.platform_support_sessions_id_seq OWNED BY public.platform_support_sessions.id;

--
-- Name: price_book_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.price_book_items (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(200) NOT NULL,
    sku character varying(64),
    unit_price numeric(10,2) NOT NULL,
    tax_rate_bp integer DEFAULT 0 NOT NULL,
    unit character varying(16),
    hsn_sac character varying(8),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);

ALTER TABLE ONLY public.price_book_items FORCE ROW LEVEL SECURITY;

--
-- Name: price_book_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.price_book_items_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: price_book_items_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.price_book_items_id_seq OWNED BY public.price_book_items.id;

--
-- Name: products; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.products (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    sku character varying NOT NULL,
    name character varying NOT NULL,
    description character varying,
    price numeric(10,2) NOT NULL,
    stock integer NOT NULL,
    reorder_point integer,
    created_at timestamp with time zone DEFAULT now()
);

ALTER TABLE ONLY public.products FORCE ROW LEVEL SECURITY;

--
-- Name: products_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.products_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: products_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.products_id_seq OWNED BY public.products.id;

--
-- Name: quote_counters; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quote_counters (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    year character varying(2) NOT NULL,
    last_number integer DEFAULT 0 NOT NULL
);

ALTER TABLE ONLY public.quote_counters FORCE ROW LEVEL SECURITY;

--
-- Name: quote_counters_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.quote_counters_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: quote_counters_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.quote_counters_id_seq OWNED BY public.quote_counters.id;

--
-- Name: quote_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quote_items (
    id integer NOT NULL,
    quote_id integer NOT NULL,
    description character varying NOT NULL,
    quantity numeric(12,3) DEFAULT 1 NOT NULL,
    unit_price numeric(10,2) NOT NULL,
    hsn_sac character varying(8),
    unit character varying(16),
    tax_rate_bp integer DEFAULT 0 NOT NULL,
    taxable_value numeric(12,2),
    tenant_id integer NOT NULL,
    price_book_item_id integer
);

ALTER TABLE ONLY public.quote_items FORCE ROW LEVEL SECURITY;

--
-- Name: quote_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.quote_items_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: quote_items_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.quote_items_id_seq OWNED BY public.quote_items.id;

--
-- Name: quotes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.quotes (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    number character varying(24),
    company_id integer,
    contact_id integer,
    status character varying(16) DEFAULT 'draft'::character varying NOT NULL,
    valid_until date,
    currency character varying(3) DEFAULT 'INR'::character varying NOT NULL,
    subtotal numeric(12,2) DEFAULT 0 NOT NULL,
    tax_total numeric(12,2) DEFAULT 0 NOT NULL,
    total_amount numeric(12,2) DEFAULT 0 NOT NULL,
    notes text,
    invoice_id integer,
    accepted_at timestamp with time zone,
    declined_at timestamp with time zone,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone,
    revision integer DEFAULT 1 NOT NULL,
    last_sent_at timestamp with time zone,
    sent_revision integer,
    supersedes_id integer,
    CONSTRAINT ck_quotes_status CHECK (((status)::text = ANY ((ARRAY['draft'::character varying, 'sent'::character varying, 'accepted'::character varying, 'declined'::character varying, 'expired'::character varying])::text[])))
);

ALTER TABLE ONLY public.quotes FORCE ROW LEVEL SECURITY;

--
-- Name: quotes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.quotes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: quotes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.quotes_id_seq OWNED BY public.quotes.id;

--
-- Name: record_attachments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.record_attachments (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    entity character varying(16) NOT NULL,
    record_id integer NOT NULL,
    file_id integer NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.record_attachments FORCE ROW LEVEL SECURITY;

--
-- Name: record_attachments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.record_attachments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: record_attachments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.record_attachments_id_seq OWNED BY public.record_attachments.id;

--
-- Name: reply_suggestions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reply_suggestions (
    id integer NOT NULL,
    message_id integer,
    suggestion text,
    rank integer,
    created_at timestamp with time zone,
    tenant_id integer NOT NULL
);

ALTER TABLE ONLY public.reply_suggestions FORCE ROW LEVEL SECURITY;

--
-- Name: reply_suggestions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.reply_suggestions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: reply_suggestions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.reply_suggestions_id_seq OWNED BY public.reply_suggestions.id;

--
-- Name: reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.reports (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(120) NOT NULL,
    dataset character varying(40) NOT NULL,
    columns json NOT NULL,
    filters json NOT NULL,
    group_by json NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.reports FORCE ROW LEVEL SECURITY;

--
-- Name: reports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.reports_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: reports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.reports_id_seq OWNED BY public.reports.id;

--
-- Name: roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.roles (
    id integer NOT NULL,
    tenant_id integer,
    name character varying NOT NULL,
    description character varying
);

ALTER TABLE ONLY public.roles FORCE ROW LEVEL SECURITY;

--
-- Name: roles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.roles_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: roles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.roles_id_seq OWNED BY public.roles.id;

--
-- Name: sales_targets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sales_targets (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    owner_id integer,
    period_start date NOT NULL,
    period_end date NOT NULL,
    amount_cents bigint NOT NULL,
    currency character varying(3) DEFAULT 'INR'::character varying NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now()
);

ALTER TABLE ONLY public.sales_targets FORCE ROW LEVEL SECURITY;

--
-- Name: sales_targets_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sales_targets_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sales_targets_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sales_targets_id_seq OWNED BY public.sales_targets.id;

--
-- Name: saved_replies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.saved_replies (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    title character varying(80) NOT NULL,
    body text NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.saved_replies FORCE ROW LEVEL SECURITY;

--
-- Name: saved_replies_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.saved_replies_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: saved_replies_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.saved_replies_id_seq OWNED BY public.saved_replies.id;

--
-- Name: saved_views; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.saved_views (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    entity character varying(16) NOT NULL,
    name character varying(80) NOT NULL,
    filters json NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_saved_views_entity CHECK (((entity)::text = ANY ((ARRAY['leads'::character varying, 'deals'::character varying, 'contacts'::character varying])::text[])))
);

ALTER TABLE ONLY public.saved_views FORCE ROW LEVEL SECURITY;

--
-- Name: saved_views_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.saved_views_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: saved_views_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.saved_views_id_seq OWNED BY public.saved_views.id;

--
-- Name: segments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.segments (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(120) NOT NULL,
    definition json NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.segments FORCE ROW LEVEL SECURITY;

--
-- Name: segments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.segments_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: segments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.segments_id_seq OWNED BY public.segments.id;

--
-- Name: sequence_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sequence_runs (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    sequence_id integer NOT NULL,
    step_position integer NOT NULL,
    subject_type character varying(20) NOT NULL,
    subject_id integer NOT NULL,
    due_at timestamp with time zone NOT NULL,
    state character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    reason character varying(300),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    ran_at timestamp with time zone,
    CONSTRAINT ck_sequence_runs_state CHECK (((state)::text = ANY ((ARRAY['pending'::character varying, 'done'::character varying, 'skipped'::character varying, 'failed'::character varying, 'stopped'::character varying])::text[])))
);

ALTER TABLE ONLY public.sequence_runs FORCE ROW LEVEL SECURITY;

--
-- Name: sequence_runs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sequence_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sequence_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sequence_runs_id_seq OWNED BY public.sequence_runs.id;

--
-- Name: sequence_steps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sequence_steps (
    id integer NOT NULL,
    sequence_id integer NOT NULL,
    "position" integer NOT NULL,
    wait_minutes integer DEFAULT 0 NOT NULL,
    action character varying(40) DEFAULT 'send_template'::character varying NOT NULL,
    channel character varying(20),
    template_id integer,
    task_title character varying(200),
    CONSTRAINT ck_sequence_steps_wait CHECK ((wait_minutes >= 0))
);

--
-- Name: sequence_steps_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sequence_steps_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sequence_steps_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sequence_steps_id_seq OWNED BY public.sequence_steps.id;

--
-- Name: sequences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sequences (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(120) NOT NULL,
    trigger character varying(40) NOT NULL,
    enabled boolean DEFAULT false NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.sequences FORCE ROW LEVEL SECURITY;

--
-- Name: sequences_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sequences_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: sequences_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sequences_id_seq OWNED BY public.sequences.id;

--
-- Name: signup_challenges; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.signup_challenges (
    id character varying(64) NOT NULL,
    answer_hash character varying(64) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone
);

--
-- Name: stock_transactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stock_transactions (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    product_id integer NOT NULL,
    qty_change integer NOT NULL,
    reason character varying NOT NULL,
    reference_id character varying,
    created_at timestamp with time zone DEFAULT now()
);

ALTER TABLE ONLY public.stock_transactions FORCE ROW LEVEL SECURITY;

--
-- Name: stock_transactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.stock_transactions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: stock_transactions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.stock_transactions_id_seq OWNED BY public.stock_transactions.id;

--
-- Name: stored_files; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stored_files (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    filename character varying(200) NOT NULL,
    stored_name character varying(64) NOT NULL,
    mime_type character varying(64) NOT NULL,
    byte_size integer NOT NULL,
    sha256 character varying(64) NOT NULL,
    uploaded_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.stored_files FORCE ROW LEVEL SECURITY;

--
-- Name: stored_files_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.stored_files_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: stored_files_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.stored_files_id_seq OWNED BY public.stored_files.id;

--
-- Name: tag_links; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tag_links (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    tag_id integer NOT NULL,
    entity character varying(16) NOT NULL,
    record_id integer NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.tag_links FORCE ROW LEVEL SECURITY;

--
-- Name: tag_links_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tag_links_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: tag_links_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tag_links_id_seq OWNED BY public.tag_links.id;

--
-- Name: tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tags (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(48) NOT NULL,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.tags FORCE ROW LEVEL SECURITY;

--
-- Name: tags_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tags_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: tags_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tags_id_seq OWNED BY public.tags.id;

--
-- Name: tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tasks (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    owner_id integer,
    created_by integer,
    title character varying(200) NOT NULL,
    notes text,
    due_at timestamp with time zone,
    status character varying(16) DEFAULT 'open'::character varying NOT NULL,
    completed_at timestamp with time zone,
    contact_id integer,
    deal_id integer,
    lead_id integer,
    conversation_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_tasks_done_has_completion CHECK (((((status)::text = 'done'::text) AND (completed_at IS NOT NULL)) OR ((status)::text <> 'done'::text))),
    CONSTRAINT ck_tasks_status CHECK (((status)::text = ANY ((ARRAY['open'::character varying, 'done'::character varying, 'cancelled'::character varying])::text[])))
);

ALTER TABLE ONLY public.tasks FORCE ROW LEVEL SECURITY;

--
-- Name: tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tasks_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: tasks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tasks_id_seq OWNED BY public.tasks.id;

--
-- Name: tenants; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenants (
    id integer NOT NULL,
    name character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    resend_api_key character varying,
    wa_access_token character varying,
    wa_phone_number_id character varying,
    wa_business_account_id character varying,
    currency character varying(3) DEFAULT 'INR'::character varying NOT NULL,
    message_retention_days integer,
    ai_context_ttl_hours integer DEFAULT 24 NOT NULL,
    activity_retention_days integer,
    legal_name character varying(160),
    gstin character varying(15),
    state_code character varying(2),
    address_line1 character varying(160),
    address_line2 character varying(160),
    city character varying(80),
    postal_code character varying(10),
    invoice_series_prefix character varying(8),
    next_invoice_serial integer DEFAULT 1 NOT NULL,
    first_invoice_issued_at timestamp with time zone,
    email_from_address character varying(254),
    email_from_name character varying(120),
    dunning_enabled boolean DEFAULT false NOT NULL,
    payments_provider character varying(24),
    payments_key_id character varying(120),
    payments_key_secret character varying,
    payments_webhook_secret character varying,
    plan character varying(20) DEFAULT 'starter'::character varying NOT NULL,
    page_revisit_alerts boolean DEFAULT true NOT NULL,
    suspended_at timestamp with time zone,
    suspended_reason character varying(200),
    round_robin_leads boolean DEFAULT true NOT NULL,
    round_robin_last_user_id integer,
    lead_assignment_fallback_user_id integer,
    timezone character varying(64) DEFAULT 'Asia/Kolkata'::character varying NOT NULL,
    CONSTRAINT ck_tenants_activity_retention_positive CHECK (((activity_retention_days IS NULL) OR (activity_retention_days >= 1))),
    CONSTRAINT ck_tenants_ai_context_ttl_positive CHECK (((ai_context_ttl_hours >= 1) AND (ai_context_ttl_hours <= 8760))),
    CONSTRAINT ck_tenants_message_retention_positive CHECK (((message_retention_days IS NULL) OR (message_retention_days >= 1)))
);

ALTER TABLE ONLY public.tenants FORCE ROW LEVEL SECURITY;

--
-- Name: tenants_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tenants_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: tenants_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tenants_id_seq OWNED BY public.tenants.id;

--
-- Name: user_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_sessions (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    user_id integer NOT NULL,
    jti character varying(64) NOT NULL,
    user_agent text,
    ip_address character varying(64),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone
);

ALTER TABLE ONLY public.user_sessions FORCE ROW LEVEL SECURITY;

--
-- Name: user_sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.user_sessions_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: user_sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.user_sessions_id_seq OWNED BY public.user_sessions.id;

--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id integer NOT NULL,
    name character varying,
    phone_number character varying,
    email character varying NOT NULL,
    hashed_password character varying NOT NULL,
    role_id integer,
    tenant_id integer NOT NULL,
    created_at timestamp with time zone,
    token_version integer DEFAULT 0 NOT NULL,
    email_verified_at timestamp with time zone,
    mfa_secret_encrypted text,
    mfa_enabled_at timestamp with time zone,
    mfa_last_step bigint,
    in_lead_pool boolean DEFAULT true NOT NULL,
    assignment_status character varying(16) DEFAULT 'available'::character varying NOT NULL
);

ALTER TABLE ONLY public.users FORCE ROW LEVEL SECURITY;

--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;

--
-- Name: v_avg_response; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.v_avg_response AS
 SELECT conversation_id,
    (EXTRACT(epoch FROM (max(created_at) - min(created_at))) / (GREATEST((count(*) - 1), (1)::bigint))::numeric) AS avg_response_seconds
   FROM public.chat_messages
  GROUP BY conversation_id;

--
-- Name: whatsapp_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.whatsapp_templates (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    name character varying(512) NOT NULL,
    language character varying(16) DEFAULT 'en_US'::character varying NOT NULL,
    category character varying(16) NOT NULL,
    status character varying(16) DEFAULT 'DRAFT'::character varying NOT NULL,
    components json NOT NULL,
    meta_template_id character varying(64),
    rejection_reason text,
    submitted_at timestamp with time zone,
    last_synced_at timestamp with time zone,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_whatsapp_templates_category CHECK (((category)::text = ANY ((ARRAY['MARKETING'::character varying, 'UTILITY'::character varying, 'AUTHENTICATION'::character varying])::text[]))),
    CONSTRAINT ck_whatsapp_templates_status CHECK (((status)::text = ANY ((ARRAY['DRAFT'::character varying, 'PENDING'::character varying, 'APPROVED'::character varying, 'REJECTED'::character varying, 'PAUSED'::character varying, 'DISABLED'::character varying])::text[])))
);

ALTER TABLE ONLY public.whatsapp_templates FORCE ROW LEVEL SECURITY;

--
-- Name: whatsapp_templates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.whatsapp_templates_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: whatsapp_templates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.whatsapp_templates_id_seq OWNED BY public.whatsapp_templates.id;

--
-- Name: workspace_modules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workspace_modules (
    id integer NOT NULL,
    tenant_id integer NOT NULL,
    module character varying(32) NOT NULL,
    enabled boolean NOT NULL,
    updated_by integer,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE ONLY public.workspace_modules FORCE ROW LEVEL SECURITY;

--
-- Name: workspace_modules_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workspace_modules_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;

--
-- Name: workspace_modules_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workspace_modules_id_seq OWNED BY public.workspace_modules.id;

--
-- Name: activities id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activities ALTER COLUMN id SET DEFAULT nextval('public.activities_id_seq'::regclass);

--
-- Name: activity_feed id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_feed ALTER COLUMN id SET DEFAULT nextval('public.activity_feed_id_seq'::regclass);

--
-- Name: ai_calls id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_calls ALTER COLUMN id SET DEFAULT nextval('public.ai_calls_id_seq'::regclass);

--
-- Name: audit_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs ALTER COLUMN id SET DEFAULT nextval('public.audit_logs_id_seq'::regclass);

--
-- Name: automation_runs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_runs ALTER COLUMN id SET DEFAULT nextval('public.automation_runs_id_seq'::regclass);

--
-- Name: automations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automations ALTER COLUMN id SET DEFAULT nextval('public.automations_id_seq'::regclass);

--
-- Name: bulk_jobs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_jobs ALTER COLUMN id SET DEFAULT nextval('public.bulk_jobs_id_seq'::regclass);

--
-- Name: bulk_messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_messages ALTER COLUMN id SET DEFAULT nextval('public.bulk_messages_id_seq'::regclass);

--
-- Name: chat_messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages ALTER COLUMN id SET DEFAULT nextval('public.chat_messages_id_seq'::regclass);

--
-- Name: companies id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies ALTER COLUMN id SET DEFAULT nextval('public.companies_id_seq'::regclass);

--
-- Name: consent_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.consent_events ALTER COLUMN id SET DEFAULT nextval('public.consent_events_id_seq'::regclass);

--
-- Name: contact_companies id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contact_companies ALTER COLUMN id SET DEFAULT nextval('public.contact_companies_id_seq'::regclass);

--
-- Name: contacts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts ALTER COLUMN id SET DEFAULT nextval('public.contacts_id_seq'::regclass);

--
-- Name: conversation_merges id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_merges ALTER COLUMN id SET DEFAULT nextval('public.conversation_merges_id_seq'::regclass);

--
-- Name: conversations id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations ALTER COLUMN id SET DEFAULT nextval('public.conversations_id_seq'::regclass);

--
-- Name: credit_notes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.credit_notes ALTER COLUMN id SET DEFAULT nextval('public.credit_notes_id_seq'::regclass);

--
-- Name: custom_field_definitions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.custom_field_definitions ALTER COLUMN id SET DEFAULT nextval('public.custom_field_definitions_id_seq'::regclass);

--
-- Name: deal_attachments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_attachments ALTER COLUMN id SET DEFAULT nextval('public.deal_attachments_id_seq'::regclass);

--
-- Name: deal_stages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_stages ALTER COLUMN id SET DEFAULT nextval('public.deal_stages_id_seq'::regclass);

--
-- Name: deals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deals ALTER COLUMN id SET DEFAULT nextval('public.deals_id_seq'::regclass);

--
-- Name: email_queue id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_queue ALTER COLUMN id SET DEFAULT nextval('public.email_queue_id_seq'::regclass);

--
-- Name: email_templates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_templates ALTER COLUMN id SET DEFAULT nextval('public.email_templates_id_seq'::regclass);

--
-- Name: embeddings id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.embeddings ALTER COLUMN id SET DEFAULT nextval('public.embeddings_id_seq'::regclass);

--
-- Name: export_jobs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.export_jobs ALTER COLUMN id SET DEFAULT nextval('public.export_jobs_id_seq'::regclass);

--
-- Name: followup_dismissals id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup_dismissals ALTER COLUMN id SET DEFAULT nextval('public.followup_dismissals_id_seq'::regclass);

--
-- Name: idempotency_keys id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.idempotency_keys ALTER COLUMN id SET DEFAULT nextval('public.idempotency_keys_id_seq'::regclass);

--
-- Name: ingest_keys id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingest_keys ALTER COLUMN id SET DEFAULT nextval('public.ingest_keys_id_seq'::regclass);

--
-- Name: invites id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invites ALTER COLUMN id SET DEFAULT nextval('public.invites_id_seq'::regclass);

--
-- Name: invoice_history id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_history ALTER COLUMN id SET DEFAULT nextval('public.invoice_history_id_seq'::regclass);

--
-- Name: invoice_items id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_items ALTER COLUMN id SET DEFAULT nextval('public.invoice_items_id_seq'::regclass);

--
-- Name: invoice_reminders id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_reminders ALTER COLUMN id SET DEFAULT nextval('public.invoice_reminders_id_seq'::regclass);

--
-- Name: invoice_schedule_items id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_items ALTER COLUMN id SET DEFAULT nextval('public.invoice_schedule_items_id_seq'::regclass);

--
-- Name: invoice_schedule_runs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_runs ALTER COLUMN id SET DEFAULT nextval('public.invoice_schedule_runs_id_seq'::regclass);

--
-- Name: invoice_schedules id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedules ALTER COLUMN id SET DEFAULT nextval('public.invoice_schedules_id_seq'::regclass);

--
-- Name: invoices id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoices ALTER COLUMN id SET DEFAULT nextval('public.invoices_id_seq'::regclass);

--
-- Name: lead_capture_forms id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_capture_forms ALTER COLUMN id SET DEFAULT nextval('public.lead_capture_forms_id_seq'::regclass);

--
-- Name: lead_provenance id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_provenance ALTER COLUMN id SET DEFAULT nextval('public.lead_provenance_id_seq'::regclass);

--
-- Name: leads id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads ALTER COLUMN id SET DEFAULT nextval('public.leads_id_seq'::regclass);

--
-- Name: ledger_entries id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ledger_entries ALTER COLUMN id SET DEFAULT nextval('public.ledger_entries_id_seq'::regclass);

--
-- Name: legal_acceptances id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.legal_acceptances ALTER COLUMN id SET DEFAULT nextval('public.legal_acceptances_id_seq'::regclass);

--
-- Name: mailbox_connections id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_connections ALTER COLUMN id SET DEFAULT nextval('public.mailbox_connections_id_seq'::regclass);

--
-- Name: mailbox_oauth_states id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_oauth_states ALTER COLUMN id SET DEFAULT nextval('public.mailbox_oauth_states_id_seq'::regclass);

--
-- Name: message_media id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_media ALTER COLUMN id SET DEFAULT nextval('public.message_media_id_seq'::regclass);

--
-- Name: message_status id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_status ALTER COLUMN id SET DEFAULT nextval('public.message_status_id_seq'::regclass);

--
-- Name: message_tombstones id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_tombstones ALTER COLUMN id SET DEFAULT nextval('public.message_tombstones_id_seq'::regclass);

--
-- Name: messages id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages ALTER COLUMN id SET DEFAULT nextval('public.messages_id_seq'::regclass);

--
-- Name: mfa_recovery_codes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mfa_recovery_codes ALTER COLUMN id SET DEFAULT nextval('public.mfa_recovery_codes_id_seq'::regclass);

--
-- Name: notifications id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications ALTER COLUMN id SET DEFAULT nextval('public.notifications_id_seq'::regclass);

--
-- Name: page_views id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.page_views ALTER COLUMN id SET DEFAULT nextval('public.page_views_id_seq'::regclass);

--
-- Name: password_resets id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_resets ALTER COLUMN id SET DEFAULT nextval('public.password_resets_id_seq'::regclass);

--
-- Name: payments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments ALTER COLUMN id SET DEFAULT nextval('public.payments_id_seq'::regclass);

--
-- Name: platform_access_log id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_access_log ALTER COLUMN id SET DEFAULT nextval('public.platform_access_log_id_seq'::regclass);

--
-- Name: platform_owners id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_owners ALTER COLUMN id SET DEFAULT nextval('public.platform_owners_id_seq'::regclass);

--
-- Name: platform_support_sessions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_support_sessions ALTER COLUMN id SET DEFAULT nextval('public.platform_support_sessions_id_seq'::regclass);

--
-- Name: price_book_items id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.price_book_items ALTER COLUMN id SET DEFAULT nextval('public.price_book_items_id_seq'::regclass);

--
-- Name: products id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.products ALTER COLUMN id SET DEFAULT nextval('public.products_id_seq'::regclass);

--
-- Name: quote_counters id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_counters ALTER COLUMN id SET DEFAULT nextval('public.quote_counters_id_seq'::regclass);

--
-- Name: quote_items id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_items ALTER COLUMN id SET DEFAULT nextval('public.quote_items_id_seq'::regclass);

--
-- Name: quotes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes ALTER COLUMN id SET DEFAULT nextval('public.quotes_id_seq'::regclass);

--
-- Name: record_attachments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.record_attachments ALTER COLUMN id SET DEFAULT nextval('public.record_attachments_id_seq'::regclass);

--
-- Name: reply_suggestions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reply_suggestions ALTER COLUMN id SET DEFAULT nextval('public.reply_suggestions_id_seq'::regclass);

--
-- Name: reports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports ALTER COLUMN id SET DEFAULT nextval('public.reports_id_seq'::regclass);

--
-- Name: roles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles ALTER COLUMN id SET DEFAULT nextval('public.roles_id_seq'::regclass);

--
-- Name: sales_targets id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sales_targets ALTER COLUMN id SET DEFAULT nextval('public.sales_targets_id_seq'::regclass);

--
-- Name: saved_replies id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_replies ALTER COLUMN id SET DEFAULT nextval('public.saved_replies_id_seq'::regclass);

--
-- Name: saved_views id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_views ALTER COLUMN id SET DEFAULT nextval('public.saved_views_id_seq'::regclass);

--
-- Name: segments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.segments ALTER COLUMN id SET DEFAULT nextval('public.segments_id_seq'::regclass);

--
-- Name: sequence_runs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_runs ALTER COLUMN id SET DEFAULT nextval('public.sequence_runs_id_seq'::regclass);

--
-- Name: sequence_steps id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_steps ALTER COLUMN id SET DEFAULT nextval('public.sequence_steps_id_seq'::regclass);

--
-- Name: sequences id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequences ALTER COLUMN id SET DEFAULT nextval('public.sequences_id_seq'::regclass);

--
-- Name: stock_transactions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_transactions ALTER COLUMN id SET DEFAULT nextval('public.stock_transactions_id_seq'::regclass);

--
-- Name: stored_files id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stored_files ALTER COLUMN id SET DEFAULT nextval('public.stored_files_id_seq'::regclass);

--
-- Name: tag_links id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tag_links ALTER COLUMN id SET DEFAULT nextval('public.tag_links_id_seq'::regclass);

--
-- Name: tags id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tags ALTER COLUMN id SET DEFAULT nextval('public.tags_id_seq'::regclass);

--
-- Name: tasks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks ALTER COLUMN id SET DEFAULT nextval('public.tasks_id_seq'::regclass);

--
-- Name: tenants id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenants ALTER COLUMN id SET DEFAULT nextval('public.tenants_id_seq'::regclass);

--
-- Name: user_sessions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions ALTER COLUMN id SET DEFAULT nextval('public.user_sessions_id_seq'::regclass);

--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);

--
-- Name: whatsapp_templates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates ALTER COLUMN id SET DEFAULT nextval('public.whatsapp_templates_id_seq'::regclass);

--
-- Name: workspace_modules id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_modules ALTER COLUMN id SET DEFAULT nextval('public.workspace_modules_id_seq'::regclass);

--
-- Name: activities activities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activities
    ADD CONSTRAINT activities_pkey PRIMARY KEY (id);

--
-- Name: activity_feed activity_feed_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_feed
    ADD CONSTRAINT activity_feed_pkey PRIMARY KEY (id);

--
-- Name: ai_calls ai_calls_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_calls
    ADD CONSTRAINT ai_calls_pkey PRIMARY KEY (id);

--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);

--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);

--
-- Name: automation_runs automation_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_runs
    ADD CONSTRAINT automation_runs_pkey PRIMARY KEY (id);

--
-- Name: automations automations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automations
    ADD CONSTRAINT automations_pkey PRIMARY KEY (id);

--
-- Name: bulk_jobs bulk_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_jobs
    ADD CONSTRAINT bulk_jobs_pkey PRIMARY KEY (id);

--
-- Name: bulk_messages bulk_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_messages
    ADD CONSTRAINT bulk_messages_pkey PRIMARY KEY (id);

--
-- Name: chat_messages chat_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_pkey PRIMARY KEY (id);

--
-- Name: companies companies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies
    ADD CONSTRAINT companies_pkey PRIMARY KEY (id);

--
-- Name: consent_events consent_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.consent_events
    ADD CONSTRAINT consent_events_pkey PRIMARY KEY (id);

--
-- Name: contact_companies contact_companies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contact_companies
    ADD CONSTRAINT contact_companies_pkey PRIMARY KEY (id);

--
-- Name: contacts contacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_pkey PRIMARY KEY (id);

--
-- Name: conversation_merges conversation_merges_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversation_merges
    ADD CONSTRAINT conversation_merges_pkey PRIMARY KEY (id);

--
-- Name: conversations conversations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_pkey PRIMARY KEY (id);

--
-- Name: credit_notes credit_notes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.credit_notes
    ADD CONSTRAINT credit_notes_pkey PRIMARY KEY (id);

--
-- Name: custom_field_definitions custom_field_definitions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.custom_field_definitions
    ADD CONSTRAINT custom_field_definitions_pkey PRIMARY KEY (id);

--
-- Name: deal_attachments deal_attachments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_attachments
    ADD CONSTRAINT deal_attachments_pkey PRIMARY KEY (id);

--
-- Name: deal_stages deal_stages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_stages
    ADD CONSTRAINT deal_stages_pkey PRIMARY KEY (id);

--
-- Name: deals deals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deals
    ADD CONSTRAINT deals_pkey PRIMARY KEY (id);

--
-- Name: email_queue email_queue_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_queue
    ADD CONSTRAINT email_queue_pkey PRIMARY KEY (id);

--
-- Name: email_templates email_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_templates
    ADD CONSTRAINT email_templates_pkey PRIMARY KEY (id);

--
-- Name: embeddings embeddings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.embeddings
    ADD CONSTRAINT embeddings_pkey PRIMARY KEY (id);

--
-- Name: export_jobs export_jobs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.export_jobs
    ADD CONSTRAINT export_jobs_pkey PRIMARY KEY (id);

--
-- Name: followup_dismissals followup_dismissals_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup_dismissals
    ADD CONSTRAINT followup_dismissals_pkey PRIMARY KEY (id);

--
-- Name: idempotency_keys idempotency_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.idempotency_keys
    ADD CONSTRAINT idempotency_keys_pkey PRIMARY KEY (id);

--
-- Name: ingest_keys ingest_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingest_keys
    ADD CONSTRAINT ingest_keys_pkey PRIMARY KEY (id);

--
-- Name: invites invites_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_pkey PRIMARY KEY (id);

--
-- Name: invites invites_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_token_hash_key UNIQUE (token_hash);

--
-- Name: invoice_history invoice_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_history
    ADD CONSTRAINT invoice_history_pkey PRIMARY KEY (id);

--
-- Name: invoice_items invoice_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_items
    ADD CONSTRAINT invoice_items_pkey PRIMARY KEY (id);

--
-- Name: invoice_reminders invoice_reminders_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_reminders
    ADD CONSTRAINT invoice_reminders_pkey PRIMARY KEY (id);

--
-- Name: invoice_schedule_items invoice_schedule_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_items
    ADD CONSTRAINT invoice_schedule_items_pkey PRIMARY KEY (id);

--
-- Name: invoice_schedule_runs invoice_schedule_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_runs
    ADD CONSTRAINT invoice_schedule_runs_pkey PRIMARY KEY (id);

--
-- Name: invoice_schedules invoice_schedules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedules
    ADD CONSTRAINT invoice_schedules_pkey PRIMARY KEY (id);

--
-- Name: invoices invoices_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoices
    ADD CONSTRAINT invoices_pkey PRIMARY KEY (id);

--
-- Name: lead_capture_forms lead_capture_forms_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_capture_forms
    ADD CONSTRAINT lead_capture_forms_pkey PRIMARY KEY (id);

--
-- Name: lead_provenance lead_provenance_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_provenance
    ADD CONSTRAINT lead_provenance_pkey PRIMARY KEY (id);

--
-- Name: leads leads_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT leads_pkey PRIMARY KEY (id);

--
-- Name: ledger_entries ledger_entries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ledger_entries
    ADD CONSTRAINT ledger_entries_pkey PRIMARY KEY (id);

--
-- Name: legal_acceptances legal_acceptances_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.legal_acceptances
    ADD CONSTRAINT legal_acceptances_pkey PRIMARY KEY (id);

--
-- Name: mailbox_connections mailbox_connections_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_connections
    ADD CONSTRAINT mailbox_connections_pkey PRIMARY KEY (id);

--
-- Name: mailbox_oauth_states mailbox_oauth_states_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_oauth_states
    ADD CONSTRAINT mailbox_oauth_states_pkey PRIMARY KEY (id);

--
-- Name: message_media message_media_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_media
    ADD CONSTRAINT message_media_pkey PRIMARY KEY (id);

--
-- Name: message_media message_media_storage_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_media
    ADD CONSTRAINT message_media_storage_key_key UNIQUE (storage_key);

--
-- Name: message_status message_status_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_status
    ADD CONSTRAINT message_status_pkey PRIMARY KEY (id);

--
-- Name: message_tombstones message_tombstones_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_tombstones
    ADD CONSTRAINT message_tombstones_pkey PRIMARY KEY (id);

--
-- Name: messages messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_pkey PRIMARY KEY (id);

--
-- Name: mfa_recovery_codes mfa_recovery_codes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mfa_recovery_codes
    ADD CONSTRAINT mfa_recovery_codes_pkey PRIMARY KEY (id);

--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);

--
-- Name: page_views page_views_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.page_views
    ADD CONSTRAINT page_views_pkey PRIMARY KEY (id);

--
-- Name: password_resets password_resets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_resets
    ADD CONSTRAINT password_resets_pkey PRIMARY KEY (id);

--
-- Name: password_resets password_resets_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_resets
    ADD CONSTRAINT password_resets_token_hash_key UNIQUE (token_hash);

--
-- Name: payments payments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);

--
-- Name: platform_access_log platform_access_log_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_access_log
    ADD CONSTRAINT platform_access_log_pkey PRIMARY KEY (id);

--
-- Name: platform_owners platform_owners_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_owners
    ADD CONSTRAINT platform_owners_pkey PRIMARY KEY (id);

--
-- Name: platform_owners platform_owners_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_owners
    ADD CONSTRAINT platform_owners_user_id_key UNIQUE (user_id);

--
-- Name: platform_support_sessions platform_support_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_support_sessions
    ADD CONSTRAINT platform_support_sessions_pkey PRIMARY KEY (id);

--
-- Name: price_book_items price_book_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.price_book_items
    ADD CONSTRAINT price_book_items_pkey PRIMARY KEY (id);

--
-- Name: products products_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.products
    ADD CONSTRAINT products_pkey PRIMARY KEY (id);

--
-- Name: quote_counters quote_counters_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_counters
    ADD CONSTRAINT quote_counters_pkey PRIMARY KEY (id);

--
-- Name: quote_items quote_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_items
    ADD CONSTRAINT quote_items_pkey PRIMARY KEY (id);

--
-- Name: quotes quotes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes
    ADD CONSTRAINT quotes_pkey PRIMARY KEY (id);

--
-- Name: record_attachments record_attachments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.record_attachments
    ADD CONSTRAINT record_attachments_pkey PRIMARY KEY (id);

--
-- Name: reply_suggestions reply_suggestions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reply_suggestions
    ADD CONSTRAINT reply_suggestions_pkey PRIMARY KEY (id);

--
-- Name: reports reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_pkey PRIMARY KEY (id);

--
-- Name: roles roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);

--
-- Name: sales_targets sales_targets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sales_targets
    ADD CONSTRAINT sales_targets_pkey PRIMARY KEY (id);

--
-- Name: saved_replies saved_replies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_replies
    ADD CONSTRAINT saved_replies_pkey PRIMARY KEY (id);

--
-- Name: saved_views saved_views_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_views
    ADD CONSTRAINT saved_views_pkey PRIMARY KEY (id);

--
-- Name: segments segments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.segments
    ADD CONSTRAINT segments_pkey PRIMARY KEY (id);

--
-- Name: sequence_runs sequence_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_runs
    ADD CONSTRAINT sequence_runs_pkey PRIMARY KEY (id);

--
-- Name: sequence_steps sequence_steps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_steps
    ADD CONSTRAINT sequence_steps_pkey PRIMARY KEY (id);

--
-- Name: sequences sequences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequences
    ADD CONSTRAINT sequences_pkey PRIMARY KEY (id);

--
-- Name: signup_challenges signup_challenges_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.signup_challenges
    ADD CONSTRAINT signup_challenges_pkey PRIMARY KEY (id);

--
-- Name: stock_transactions stock_transactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_transactions
    ADD CONSTRAINT stock_transactions_pkey PRIMARY KEY (id);

--
-- Name: stored_files stored_files_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stored_files
    ADD CONSTRAINT stored_files_pkey PRIMARY KEY (id);

--
-- Name: stored_files stored_files_stored_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stored_files
    ADD CONSTRAINT stored_files_stored_name_key UNIQUE (stored_name);

--
-- Name: tag_links tag_links_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tag_links
    ADD CONSTRAINT tag_links_pkey PRIMARY KEY (id);

--
-- Name: tags tags_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tags
    ADD CONSTRAINT tags_pkey PRIMARY KEY (id);

--
-- Name: tasks tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_pkey PRIMARY KEY (id);

--
-- Name: tenants tenants_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenants
    ADD CONSTRAINT tenants_pkey PRIMARY KEY (id);

--
-- Name: activities uq_activities_tenant_external; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activities
    ADD CONSTRAINT uq_activities_tenant_external UNIQUE (tenant_id, external_id);

--
-- Name: automation_runs uq_automation_runs_subject; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_runs
    ADD CONSTRAINT uq_automation_runs_subject UNIQUE (automation_id, subject_type, subject_id);

--
-- Name: automations uq_automations_tenant_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automations
    ADD CONSTRAINT uq_automations_tenant_name UNIQUE (tenant_id, name);

--
-- Name: contact_companies uq_contact_companies_pair; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contact_companies
    ADD CONSTRAINT uq_contact_companies_pair UNIQUE (contact_id, company_id);

--
-- Name: contacts uq_contact_tenant_email; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT uq_contact_tenant_email UNIQUE (tenant_id, email);

--
-- Name: contacts uq_contact_tenant_phone; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT uq_contact_tenant_phone UNIQUE (tenant_id, phone);

--
-- Name: contacts uq_contacts_tenant_id_id; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT uq_contacts_tenant_id_id UNIQUE (tenant_id, id);

--
-- Name: deal_attachments uq_deal_attachments_tenant_deal_file; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_attachments
    ADD CONSTRAINT uq_deal_attachments_tenant_deal_file UNIQUE (tenant_id, deal_id, file_id);

--
-- Name: deal_stages uq_deal_stages_tenant_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_stages
    ADD CONSTRAINT uq_deal_stages_tenant_name UNIQUE (tenant_id, name);

--
-- Name: embeddings uq_embeddings_source; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.embeddings
    ADD CONSTRAINT uq_embeddings_source UNIQUE (tenant_id, source_type, source_id);

--
-- Name: followup_dismissals uq_followup_dismissal_row; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup_dismissals
    ADD CONSTRAINT uq_followup_dismissal_row UNIQUE (tenant_id, kind, conversation_id);

--
-- Name: idempotency_keys uq_idempotency_keys_tenant_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.idempotency_keys
    ADD CONSTRAINT uq_idempotency_keys_tenant_key UNIQUE (tenant_id, key);

--
-- Name: invoice_reminders uq_invoice_reminders_invoice_step_due; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_reminders
    ADD CONSTRAINT uq_invoice_reminders_invoice_step_due UNIQUE (invoice_id, step, due_on);

--
-- Name: invoice_schedule_runs uq_invoice_schedule_runs_schedule_date; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_runs
    ADD CONSTRAINT uq_invoice_schedule_runs_schedule_date UNIQUE (schedule_id, run_on);

--
-- Name: lead_capture_forms uq_lead_capture_forms_tenant; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_capture_forms
    ADD CONSTRAINT uq_lead_capture_forms_tenant UNIQUE (tenant_id);

--
-- Name: lead_capture_forms uq_lead_capture_forms_token; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_capture_forms
    ADD CONSTRAINT uq_lead_capture_forms_token UNIQUE (token);

--
-- Name: message_media uq_message_media_tenant_wamid; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_media
    ADD CONSTRAINT uq_message_media_tenant_wamid UNIQUE (tenant_id, wamid);

--
-- Name: message_tombstones uq_message_tombstones_tenant_wamid; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_tombstones
    ADD CONSTRAINT uq_message_tombstones_tenant_wamid UNIQUE (tenant_id, wamid);

--
-- Name: products uq_product_tenant_sku; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.products
    ADD CONSTRAINT uq_product_tenant_sku UNIQUE (tenant_id, sku);

--
-- Name: quote_counters uq_quote_counters_tenant_year; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_counters
    ADD CONSTRAINT uq_quote_counters_tenant_year UNIQUE (tenant_id, year);

--
-- Name: record_attachments uq_record_attachment_once; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.record_attachments
    ADD CONSTRAINT uq_record_attachment_once UNIQUE (tenant_id, entity, record_id, file_id);

--
-- Name: reports uq_reports_tenant_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT uq_reports_tenant_name UNIQUE (tenant_id, name);

--
-- Name: roles uq_role_tenant_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT uq_role_tenant_name UNIQUE (tenant_id, name);

--
-- Name: sales_targets uq_sales_targets_period; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sales_targets
    ADD CONSTRAINT uq_sales_targets_period UNIQUE (tenant_id, owner_id, period_start, currency);

--
-- Name: saved_views uq_saved_views_tenant_entity_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_views
    ADD CONSTRAINT uq_saved_views_tenant_entity_name UNIQUE (tenant_id, entity, name);

--
-- Name: segments uq_segments_tenant_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.segments
    ADD CONSTRAINT uq_segments_tenant_name UNIQUE (tenant_id, name);

--
-- Name: sequence_runs uq_sequence_runs_step; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_runs
    ADD CONSTRAINT uq_sequence_runs_step UNIQUE (sequence_id, subject_type, subject_id, step_position);

--
-- Name: sequence_steps uq_sequence_steps_position; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_steps
    ADD CONSTRAINT uq_sequence_steps_position UNIQUE (sequence_id, "position");

--
-- Name: sequences uq_sequences_tenant_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequences
    ADD CONSTRAINT uq_sequences_tenant_name UNIQUE (tenant_id, name);

--
-- Name: tag_links uq_tag_link_once; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tag_links
    ADD CONSTRAINT uq_tag_link_once UNIQUE (tenant_id, tag_id, entity, record_id);

--
-- Name: whatsapp_templates uq_whatsapp_templates_name_language; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT uq_whatsapp_templates_name_language UNIQUE (tenant_id, name, language);

--
-- Name: workspace_modules uq_workspace_modules_tenant_module; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_modules
    ADD CONSTRAINT uq_workspace_modules_tenant_module UNIQUE (tenant_id, module);

--
-- Name: user_sessions user_sessions_jti_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_jti_key UNIQUE (jti);

--
-- Name: user_sessions user_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_pkey PRIMARY KEY (id);

--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);

--
-- Name: whatsapp_templates whatsapp_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT whatsapp_templates_pkey PRIMARY KEY (id);

--
-- Name: workspace_modules workspace_modules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_modules
    ADD CONSTRAINT workspace_modules_pkey PRIMARY KEY (id);

--
-- Name: ix_activities_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_id ON public.activities USING btree (id);

--
-- Name: ix_activities_tenant_channel; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_tenant_channel ON public.activities USING btree (tenant_id, channel);

--
-- Name: ix_activities_tenant_contact; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_tenant_contact ON public.activities USING btree (tenant_id, contact_id);

--
-- Name: ix_activities_tenant_deal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_tenant_deal ON public.activities USING btree (tenant_id, deal_id);

--
-- Name: ix_activities_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_tenant_id ON public.activities USING btree (tenant_id);

--
-- Name: ix_activities_tenant_lead; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_tenant_lead ON public.activities USING btree (tenant_id, lead_id);

--
-- Name: ix_activities_tenant_occurred; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activities_tenant_occurred ON public.activities USING btree (tenant_id, occurred_at DESC);

--
-- Name: ix_activity_feed_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activity_feed_category ON public.activity_feed USING btree (category);

--
-- Name: ix_activity_feed_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activity_feed_id ON public.activity_feed USING btree (id);

--
-- Name: ix_activity_feed_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activity_feed_tenant_created ON public.activity_feed USING btree (tenant_id, created_at);

--
-- Name: ix_activity_feed_user_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activity_feed_user_created ON public.activity_feed USING btree (user_id, created_at);

--
-- Name: ix_activity_feed_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activity_feed_user_id ON public.activity_feed USING btree (user_id);

--
-- Name: ix_ai_calls_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_calls_expires_at ON public.ai_calls USING btree (expires_at);

--
-- Name: ix_ai_calls_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_calls_id ON public.ai_calls USING btree (id);

--
-- Name: ix_ai_calls_tenant_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_calls_tenant_conversation ON public.ai_calls USING btree (tenant_id, conversation_id, created_at);

--
-- Name: ix_ai_calls_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_calls_tenant_created ON public.ai_calls USING btree (tenant_id, created_at);

--
-- Name: ix_ai_calls_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_calls_tenant_id ON public.ai_calls USING btree (tenant_id);

--
-- Name: ix_ai_calls_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ai_calls_user_id ON public.ai_calls USING btree (user_id);

--
-- Name: ix_audit_logs_action; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_action ON public.audit_logs USING btree (action);

--
-- Name: ix_audit_logs_actor_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_actor_id ON public.audit_logs USING btree (actor_id);

--
-- Name: ix_audit_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_created_at ON public.audit_logs USING btree (created_at);

--
-- Name: ix_audit_logs_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_entity ON public.audit_logs USING btree (entity);

--
-- Name: ix_audit_logs_entity_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_entity_id ON public.audit_logs USING btree (entity_id);

--
-- Name: ix_audit_logs_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_id ON public.audit_logs USING btree (id);

--
-- Name: ix_audit_logs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_audit_logs_tenant_id ON public.audit_logs USING btree (tenant_id);

--
-- Name: ix_automation_runs_automation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_automation_runs_automation_id ON public.automation_runs USING btree (automation_id);

--
-- Name: ix_automation_runs_due_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_automation_runs_due_at ON public.automation_runs USING btree (due_at);

--
-- Name: ix_automation_runs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_automation_runs_tenant_id ON public.automation_runs USING btree (tenant_id);

--
-- Name: ix_automations_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_automations_tenant_id ON public.automations USING btree (tenant_id);

--
-- Name: ix_bulk_jobs_channel; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_jobs_channel ON public.bulk_jobs USING btree (channel);

--
-- Name: ix_bulk_jobs_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_jobs_id ON public.bulk_jobs USING btree (id);

--
-- Name: ix_bulk_jobs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_jobs_status ON public.bulk_jobs USING btree (status);

--
-- Name: ix_bulk_jobs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_jobs_tenant_id ON public.bulk_jobs USING btree (tenant_id);

--
-- Name: ix_bulk_messages_contact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_contact_id ON public.bulk_messages USING btree (contact_id);

--
-- Name: ix_bulk_messages_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_id ON public.bulk_messages USING btree (id);

--
-- Name: ix_bulk_messages_job_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_job_id ON public.bulk_messages USING btree (job_id);

--
-- Name: ix_bulk_messages_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_status ON public.bulk_messages USING btree (status);

--
-- Name: ix_bulk_messages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_tenant_id ON public.bulk_messages USING btree (tenant_id);

--
-- Name: ix_bulk_messages_to_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_to_number ON public.bulk_messages USING btree (to_number);

--
-- Name: ix_bulk_messages_whatsapp_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bulk_messages_whatsapp_message_id ON public.bulk_messages USING btree (whatsapp_message_id);

--
-- Name: ix_chat_messages_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_chat_messages_conversation_id ON public.chat_messages USING btree (conversation_id);

--
-- Name: ix_chat_messages_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_chat_messages_message_id ON public.chat_messages USING btree (message_id);

--
-- Name: ix_chat_messages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_chat_messages_tenant_id ON public.chat_messages USING btree (tenant_id);

--
-- Name: ix_chat_messages_text_fts; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_chat_messages_text_fts ON public.chat_messages USING gin (to_tsvector('simple'::regconfig, text));

--
-- Name: ix_companies_tenant_deleted; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_companies_tenant_deleted ON public.companies USING btree (tenant_id, deleted_at);

--
-- Name: ix_companies_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_companies_tenant_id ON public.companies USING btree (tenant_id);

--
-- Name: ix_companies_tenant_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_companies_tenant_name ON public.companies USING btree (tenant_id, name);

--
-- Name: ix_consent_events_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_consent_events_lookup ON public.consent_events USING btree (tenant_id, contact_id, channel, purpose, created_at);

--
-- Name: ix_consent_events_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_consent_events_tenant_id ON public.consent_events USING btree (tenant_id);

--
-- Name: ix_contact_companies_company; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contact_companies_company ON public.contact_companies USING btree (tenant_id, company_id);

--
-- Name: ix_contact_companies_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contact_companies_tenant_id ON public.contact_companies USING btree (tenant_id);

--
-- Name: ix_contacts_company_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_company_trgm ON public.contacts USING gin (((custom_fields ->> 'company'::text)) public.gin_trgm_ops);

--
-- Name: ix_contacts_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_email ON public.contacts USING btree (email);

--
-- Name: ix_contacts_email_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_email_trgm ON public.contacts USING gin (email public.gin_trgm_ops);

--
-- Name: ix_contacts_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_id ON public.contacts USING btree (id);

--
-- Name: ix_contacts_name_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_name_trgm ON public.contacts USING gin (name public.gin_trgm_ops);

--
-- Name: ix_contacts_owner_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_owner_id ON public.contacts USING btree (owner_id);

--
-- Name: ix_contacts_phone; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_phone ON public.contacts USING btree (phone);

--
-- Name: ix_contacts_phone_trgm; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_phone_trgm ON public.contacts USING gin (phone public.gin_trgm_ops);

--
-- Name: ix_contacts_tenant_deleted; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_tenant_deleted ON public.contacts USING btree (tenant_id, deleted_at);

--
-- Name: ix_contacts_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_contacts_tenant_id ON public.contacts USING btree (tenant_id);

--
-- Name: ix_conversation_merges_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversation_merges_tenant_id ON public.conversation_merges USING btree (tenant_id);

--
-- Name: ix_conversations_assigned_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_assigned_user_id ON public.conversations USING btree (assigned_user_id);

--
-- Name: ix_conversations_customer_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_customer_number ON public.conversations USING btree (customer_number);

--
-- Name: ix_conversations_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_conversations_tenant_id ON public.conversations USING btree (tenant_id);

--
-- Name: ix_credit_notes_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_credit_notes_id ON public.credit_notes USING btree (id);

--
-- Name: ix_credit_notes_invoice_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_credit_notes_invoice_id ON public.credit_notes USING btree (invoice_id);

--
-- Name: ix_credit_notes_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_credit_notes_tenant_id ON public.credit_notes USING btree (tenant_id);

--
-- Name: ix_credit_notes_tenant_invoice; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_credit_notes_tenant_invoice ON public.credit_notes USING btree (tenant_id, invoice_id);

--
-- Name: ix_custom_field_definitions_tenant_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_custom_field_definitions_tenant_entity ON public.custom_field_definitions USING btree (tenant_id, entity);

--
-- Name: ix_custom_field_definitions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_custom_field_definitions_tenant_id ON public.custom_field_definitions USING btree (tenant_id);

--
-- Name: ix_deal_attachments_tenant; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deal_attachments_tenant ON public.deal_attachments USING btree (tenant_id);

--
-- Name: ix_deal_attachments_tenant_deal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deal_attachments_tenant_deal ON public.deal_attachments USING btree (tenant_id, deal_id);

--
-- Name: ix_deal_stages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deal_stages_tenant_id ON public.deal_stages USING btree (tenant_id);

--
-- Name: ix_deal_stages_tenant_position; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deal_stages_tenant_position ON public.deal_stages USING btree (tenant_id, "position");

--
-- Name: ix_deals_closed_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_closed_at ON public.deals USING btree (closed_at);

--
-- Name: ix_deals_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_id ON public.deals USING btree (id);

--
-- Name: ix_deals_lead_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_lead_id ON public.deals USING btree (lead_id);

--
-- Name: ix_deals_seller_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_seller_id ON public.deals USING btree (seller_id);

--
-- Name: ix_deals_stage_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_stage_id ON public.deals USING btree (stage_id);

--
-- Name: ix_deals_tenant_contact; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_tenant_contact ON public.deals USING btree (tenant_id, contact_id);

--
-- Name: ix_deals_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_tenant_id ON public.deals USING btree (tenant_id);

--
-- Name: ix_deals_tenant_stage; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_deals_tenant_stage ON public.deals USING btree (tenant_id, stage_id);

--
-- Name: ix_email_queue_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_queue_id ON public.email_queue USING btree (id);

--
-- Name: ix_email_queue_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_queue_status ON public.email_queue USING btree (status);

--
-- Name: ix_email_queue_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_queue_tenant_id ON public.email_queue USING btree (tenant_id);

--
-- Name: ix_email_templates_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_templates_id ON public.email_templates USING btree (id);

--
-- Name: ix_email_templates_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_templates_name ON public.email_templates USING btree (name);

--
-- Name: ix_email_templates_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_email_templates_tenant_id ON public.email_templates USING btree (tenant_id);

--
-- Name: ix_embeddings_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_embeddings_id ON public.embeddings USING btree (id);

--
-- Name: ix_embeddings_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_embeddings_tenant_id ON public.embeddings USING btree (tenant_id);

--
-- Name: ix_embeddings_tenant_source; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_embeddings_tenant_source ON public.embeddings USING btree (tenant_id, source_type);

--
-- Name: ix_export_jobs_expiry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_export_jobs_expiry ON public.export_jobs USING btree (expires_at) WHERE (stored_name IS NOT NULL);

--
-- Name: ix_export_jobs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_export_jobs_status ON public.export_jobs USING btree (status);

--
-- Name: ix_export_jobs_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_export_jobs_tenant_created ON public.export_jobs USING btree (tenant_id, created_at);

--
-- Name: ix_followup_dismissals_conversation_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_followup_dismissals_conversation_id ON public.followup_dismissals USING btree (conversation_id);

--
-- Name: ix_followup_dismissals_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_followup_dismissals_tenant_id ON public.followup_dismissals USING btree (tenant_id);

--
-- Name: ix_idempotency_keys_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_idempotency_keys_tenant_id ON public.idempotency_keys USING btree (tenant_id);

--
-- Name: ix_ingest_keys_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingest_keys_id ON public.ingest_keys USING btree (id);

--
-- Name: ix_ingest_keys_prefix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingest_keys_prefix ON public.ingest_keys USING btree (prefix);

--
-- Name: ix_ingest_keys_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingest_keys_tenant_id ON public.ingest_keys USING btree (tenant_id);

--
-- Name: ix_ingest_keys_tenant_prefix; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ingest_keys_tenant_prefix ON public.ingest_keys USING btree (tenant_id, prefix);

--
-- Name: ix_invites_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invites_email ON public.invites USING btree (email);

--
-- Name: ix_invites_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invites_tenant_id ON public.invites USING btree (tenant_id);

--
-- Name: ix_invoice_history_invoice; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_history_invoice ON public.invoice_history USING btree (tenant_id, invoice_id, changed_at DESC);

--
-- Name: ix_invoice_items_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_items_id ON public.invoice_items USING btree (id);

--
-- Name: ix_invoice_items_invoice_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_items_invoice_id ON public.invoice_items USING btree (invoice_id);

--
-- Name: ix_invoice_items_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_items_tenant_id ON public.invoice_items USING btree (tenant_id);

--
-- Name: ix_invoice_reminders_tenant_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_reminders_tenant_created ON public.invoice_reminders USING btree (tenant_id, created_at);

--
-- Name: ix_invoice_reminders_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_reminders_tenant_id ON public.invoice_reminders USING btree (tenant_id);

--
-- Name: ix_invoice_schedule_items_schedule_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedule_items_schedule_id ON public.invoice_schedule_items USING btree (schedule_id);

--
-- Name: ix_invoice_schedule_items_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedule_items_tenant_id ON public.invoice_schedule_items USING btree (tenant_id);

--
-- Name: ix_invoice_schedule_runs_schedule_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedule_runs_schedule_id ON public.invoice_schedule_runs USING btree (schedule_id);

--
-- Name: ix_invoice_schedule_runs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedule_runs_tenant_id ON public.invoice_schedule_runs USING btree (tenant_id);

--
-- Name: ix_invoice_schedules_contact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedules_contact_id ON public.invoice_schedules USING btree (contact_id);

--
-- Name: ix_invoice_schedules_due; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedules_due ON public.invoice_schedules USING btree (status, next_run_on);

--
-- Name: ix_invoice_schedules_next_run_on; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedules_next_run_on ON public.invoice_schedules USING btree (next_run_on);

--
-- Name: ix_invoice_schedules_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedules_status ON public.invoice_schedules USING btree (status);

--
-- Name: ix_invoice_schedules_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoice_schedules_tenant_id ON public.invoice_schedules USING btree (tenant_id);

--
-- Name: ix_invoices_contact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoices_contact_id ON public.invoices USING btree (contact_id);

--
-- Name: ix_invoices_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoices_id ON public.invoices USING btree (id);

--
-- Name: ix_invoices_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoices_status ON public.invoices USING btree (status);

--
-- Name: ix_invoices_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_invoices_tenant_id ON public.invoices USING btree (tenant_id);

--
-- Name: ix_lead_capture_forms_token; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_capture_forms_token ON public.lead_capture_forms USING btree (token);

--
-- Name: ix_lead_provenance_lead; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_provenance_lead ON public.lead_provenance USING btree (tenant_id, lead_id);

--
-- Name: ix_lead_provenance_recent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_lead_provenance_recent ON public.lead_provenance USING btree (tenant_id, imported_at DESC);

--
-- Name: ix_leads_contact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_contact_id ON public.leads USING btree (contact_id);

--
-- Name: ix_leads_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_email ON public.leads USING btree (email);

--
-- Name: ix_leads_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_id ON public.leads USING btree (id);

--
-- Name: ix_leads_owner_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_owner_id ON public.leads USING btree (owner_id);

--
-- Name: ix_leads_phone; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_phone ON public.leads USING btree (phone);

--
-- Name: ix_leads_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_status ON public.leads USING btree (status);

--
-- Name: ix_leads_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_leads_tenant_id ON public.leads USING btree (tenant_id);

--
-- Name: ix_ledger_entries_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ledger_entries_id ON public.ledger_entries USING btree (id);

--
-- Name: ix_ledger_entries_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ledger_entries_tenant_id ON public.ledger_entries USING btree (tenant_id);

--
-- Name: ix_ledger_tenant_account_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_ledger_tenant_account_created ON public.ledger_entries USING btree (tenant_id, account, created_at);

--
-- Name: ix_legal_acceptances_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_legal_acceptances_user ON public.legal_acceptances USING btree (tenant_id, user_id, accepted_at DESC);

--
-- Name: ix_mailbox_connections_tenant_deleted; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mailbox_connections_tenant_deleted ON public.mailbox_connections USING btree (tenant_id, deleted_at);

--
-- Name: ix_mailbox_connections_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mailbox_connections_tenant_id ON public.mailbox_connections USING btree (tenant_id);

--
-- Name: ix_mailbox_oauth_states_state_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_mailbox_oauth_states_state_hash ON public.mailbox_oauth_states USING btree (state_hash);

--
-- Name: ix_mailbox_oauth_states_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mailbox_oauth_states_tenant_id ON public.mailbox_oauth_states USING btree (tenant_id);

--
-- Name: ix_message_media_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_media_message_id ON public.message_media USING btree (message_id);

--
-- Name: ix_message_media_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_media_tenant_id ON public.message_media USING btree (tenant_id);

--
-- Name: ix_message_status_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_status_id ON public.message_status USING btree (id);

--
-- Name: ix_message_status_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_status_message_id ON public.message_status USING btree (message_id);

--
-- Name: ix_message_status_wa_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_status_wa_status ON public.message_status USING btree (wa_status);

--
-- Name: ix_message_tombstones_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_message_tombstones_tenant_id ON public.message_tombstones USING btree (tenant_id);

--
-- Name: ix_messages_from_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_from_number ON public.messages USING btree (from_number);

--
-- Name: ix_messages_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_id ON public.messages USING btree (id);

--
-- Name: ix_messages_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_messages_message_id ON public.messages USING btree (message_id);

--
-- Name: ix_messages_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_tenant_id ON public.messages USING btree (tenant_id);

--
-- Name: ix_messages_to_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_messages_to_number ON public.messages USING btree (to_number);

--
-- Name: ix_mfa_recovery_codes_code_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mfa_recovery_codes_code_hash ON public.mfa_recovery_codes USING btree (code_hash);

--
-- Name: ix_mfa_recovery_codes_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mfa_recovery_codes_tenant_id ON public.mfa_recovery_codes USING btree (tenant_id);

--
-- Name: ix_mfa_recovery_codes_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mfa_recovery_codes_user_id ON public.mfa_recovery_codes USING btree (user_id);

--
-- Name: ix_mfa_recovery_codes_user_unused; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_mfa_recovery_codes_user_unused ON public.mfa_recovery_codes USING btree (user_id, used_at);

--
-- Name: ix_notifications_recipient; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_recipient ON public.notifications USING btree (tenant_id, user_id, created_at);

--
-- Name: ix_notifications_unread; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_notifications_unread ON public.notifications USING btree (tenant_id, user_id) WHERE (read_at IS NULL);

--
-- Name: ix_page_views_lead; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_page_views_lead ON public.page_views USING btree (tenant_id, lead_id);

--
-- Name: ix_page_views_page; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_page_views_page ON public.page_views USING btree (tenant_id, path, occurred_at);

--
-- Name: ix_page_views_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_page_views_tenant_id ON public.page_views USING btree (tenant_id);

--
-- Name: ix_page_views_visitor; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_page_views_visitor ON public.page_views USING btree (tenant_id, visitor_id);

--
-- Name: ix_password_resets_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_password_resets_tenant_id ON public.password_resets USING btree (tenant_id);

--
-- Name: ix_password_resets_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_password_resets_user_id ON public.password_resets USING btree (user_id);

--
-- Name: ix_payments_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payments_id ON public.payments USING btree (id);

--
-- Name: ix_payments_invoice_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payments_invoice_id ON public.payments USING btree (invoice_id);

--
-- Name: ix_payments_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_payments_tenant_id ON public.payments USING btree (tenant_id);

--
-- Name: ix_platform_access_log_owner_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_access_log_owner_created ON public.platform_access_log USING btree (owner_id, created_at);

--
-- Name: ix_platform_support_sessions_owner_tenant; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_platform_support_sessions_owner_tenant ON public.platform_support_sessions USING btree (owner_id, subject_tenant_id);

--
-- Name: ix_price_book_items_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_price_book_items_tenant_id ON public.price_book_items USING btree (tenant_id);

--
-- Name: ix_price_book_items_tenant_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_price_book_items_tenant_name ON public.price_book_items USING btree (tenant_id, name);

--
-- Name: ix_products_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_products_id ON public.products USING btree (id);

--
-- Name: ix_products_sku; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_products_sku ON public.products USING btree (sku);

--
-- Name: ix_products_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_products_tenant_id ON public.products USING btree (tenant_id);

--
-- Name: ix_quote_items_quote_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quote_items_quote_id ON public.quote_items USING btree (quote_id);

--
-- Name: ix_quote_items_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quote_items_tenant_id ON public.quote_items USING btree (tenant_id);

--
-- Name: ix_quotes_supersedes_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotes_supersedes_id ON public.quotes USING btree (supersedes_id);

--
-- Name: ix_quotes_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotes_tenant_id ON public.quotes USING btree (tenant_id);

--
-- Name: ix_quotes_tenant_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_quotes_tenant_status ON public.quotes USING btree (tenant_id, status);

--
-- Name: ix_record_attachments_record; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_record_attachments_record ON public.record_attachments USING btree (tenant_id, entity, record_id);

--
-- Name: ix_record_attachments_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_record_attachments_tenant_id ON public.record_attachments USING btree (tenant_id);

--
-- Name: ix_reply_suggestions_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reply_suggestions_id ON public.reply_suggestions USING btree (id);

--
-- Name: ix_reply_suggestions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reply_suggestions_tenant_id ON public.reply_suggestions USING btree (tenant_id);

--
-- Name: ix_reports_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_reports_tenant_id ON public.reports USING btree (tenant_id);

--
-- Name: ix_roles_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_roles_id ON public.roles USING btree (id);

--
-- Name: ix_roles_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_roles_tenant_id ON public.roles USING btree (tenant_id);

--
-- Name: ix_sales_targets_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sales_targets_id ON public.sales_targets USING btree (id);

--
-- Name: ix_sales_targets_owner_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sales_targets_owner_id ON public.sales_targets USING btree (owner_id);

--
-- Name: ix_sales_targets_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sales_targets_tenant_id ON public.sales_targets USING btree (tenant_id);

--
-- Name: ix_saved_replies_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_saved_replies_tenant_id ON public.saved_replies USING btree (tenant_id);

--
-- Name: ix_saved_views_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_saved_views_tenant_id ON public.saved_views USING btree (tenant_id);

--
-- Name: ix_segments_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_segments_tenant_id ON public.segments USING btree (tenant_id);

--
-- Name: ix_sequence_runs_due_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sequence_runs_due_at ON public.sequence_runs USING btree (due_at);

--
-- Name: ix_sequence_runs_sequence_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sequence_runs_sequence_id ON public.sequence_runs USING btree (sequence_id);

--
-- Name: ix_sequence_runs_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sequence_runs_tenant_id ON public.sequence_runs USING btree (tenant_id);

--
-- Name: ix_sequence_steps_sequence_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sequence_steps_sequence_id ON public.sequence_steps USING btree (sequence_id);

--
-- Name: ix_sequences_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_sequences_tenant_id ON public.sequences USING btree (tenant_id);

--
-- Name: ix_signup_challenges_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_signup_challenges_expires_at ON public.signup_challenges USING btree (expires_at);

--
-- Name: ix_stock_transactions_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stock_transactions_id ON public.stock_transactions USING btree (id);

--
-- Name: ix_stock_transactions_product_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stock_transactions_product_id ON public.stock_transactions USING btree (product_id);

--
-- Name: ix_stock_transactions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stock_transactions_tenant_id ON public.stock_transactions USING btree (tenant_id);

--
-- Name: ix_stored_files_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_stored_files_tenant_id ON public.stored_files USING btree (tenant_id);

--
-- Name: ix_tag_links_record; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_links_record ON public.tag_links USING btree (tenant_id, entity, record_id);

--
-- Name: ix_tag_links_tag_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_links_tag_id ON public.tag_links USING btree (tag_id);

--
-- Name: ix_tag_links_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_links_tenant_id ON public.tag_links USING btree (tenant_id);

--
-- Name: ix_tags_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tags_tenant_id ON public.tags USING btree (tenant_id);

--
-- Name: ix_tasks_contact; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_contact ON public.tasks USING btree (tenant_id, contact_id);

--
-- Name: ix_tasks_conversation; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_conversation ON public.tasks USING btree (tenant_id, conversation_id);

--
-- Name: ix_tasks_deal; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_deal ON public.tasks USING btree (tenant_id, deal_id);

--
-- Name: ix_tasks_lead; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_lead ON public.tasks USING btree (tenant_id, lead_id);

--
-- Name: ix_tasks_owner_due; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tasks_owner_due ON public.tasks USING btree (tenant_id, owner_id, status, due_at);

--
-- Name: ix_tenants_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenants_id ON public.tenants USING btree (id);

--
-- Name: ix_tenants_wa_phone_number_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tenants_wa_phone_number_id ON public.tenants USING btree (wa_phone_number_id);

--
-- Name: ix_user_sessions_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_tenant_id ON public.user_sessions USING btree (tenant_id);

--
-- Name: ix_user_sessions_user_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_user_active ON public.user_sessions USING btree (user_id, revoked_at);

--
-- Name: ix_user_sessions_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_user_sessions_user_id ON public.user_sessions USING btree (user_id);

--
-- Name: ix_users_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_email ON public.users USING btree (email);

--
-- Name: ix_users_email_lower; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX ix_users_email_lower ON public.users USING btree (lower((email)::text));

--
-- Name: ix_users_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_users_id ON public.users USING btree (id);

--
-- Name: ix_users_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_users_tenant_id ON public.users USING btree (tenant_id);

--
-- Name: ix_whatsapp_templates_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_whatsapp_templates_tenant_id ON public.whatsapp_templates USING btree (tenant_id);

--
-- Name: ix_workspace_modules_tenant_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_workspace_modules_tenant_id ON public.workspace_modules USING btree (tenant_id);

--
-- Name: uq_companies_tenant_domain; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_companies_tenant_domain ON public.companies USING btree (tenant_id, domain) WHERE (domain IS NOT NULL);

--
-- Name: uq_custom_field_definitions_tenant_entity_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_custom_field_definitions_tenant_entity_key ON public.custom_field_definitions USING btree (tenant_id, entity, key) WHERE (deleted_at IS NULL);

--
-- Name: uq_deals_converted_lead; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_deals_converted_lead ON public.deals USING btree (lead_id) WHERE converted_from_lead;

--
-- Name: uq_invoice_tenant_fy_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_invoice_tenant_fy_number ON public.invoices USING btree (tenant_id, financial_year, invoice_number) WHERE (invoice_number IS NOT NULL);

--
-- Name: uq_notifications_tenant_user_dedupe; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_notifications_tenant_user_dedupe ON public.notifications USING btree (tenant_id, user_id, dedupe_key) WHERE (dedupe_key IS NOT NULL);

--
-- Name: uq_payment_tenant_reference; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_payment_tenant_reference ON public.payments USING btree (tenant_id, reference_id) WHERE (reference_id IS NOT NULL);

--
-- Name: uq_price_book_items_tenant_sku; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_price_book_items_tenant_sku ON public.price_book_items USING btree (tenant_id, sku) WHERE ((deleted_at IS NULL) AND (sku IS NOT NULL));

--
-- Name: uq_quotes_tenant_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_quotes_tenant_number ON public.quotes USING btree (tenant_id, number) WHERE (number IS NOT NULL);

--
-- Name: uq_tags_tenant_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tags_tenant_name ON public.tags USING btree (tenant_id, lower((name)::text));

--
-- Name: invoice_history trg_invoice_history_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_invoice_history_append_only BEFORE DELETE OR UPDATE ON public.invoice_history FOR EACH ROW EXECUTE FUNCTION public.invoice_history_is_append_only();

--
-- Name: invoices trg_invoice_history_invoices; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_invoice_history_invoices AFTER INSERT OR UPDATE ON public.invoices FOR EACH ROW EXECUTE FUNCTION public.invoice_history_capture();

--
-- Name: invoice_items trg_invoice_history_items; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_invoice_history_items AFTER INSERT OR DELETE OR UPDATE ON public.invoice_items FOR EACH ROW EXECUTE FUNCTION public.invoice_history_capture();

--
-- Name: payments trg_invoice_history_payments; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_invoice_history_payments AFTER INSERT OR DELETE OR UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.invoice_history_capture();

--
-- Name: lead_provenance trg_lead_provenance_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_lead_provenance_append_only BEFORE DELETE OR UPDATE ON public.lead_provenance FOR EACH ROW EXECUTE FUNCTION public.lead_provenance_is_append_only();

--
-- Name: legal_acceptances trg_legal_acceptances_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_legal_acceptances_append_only BEFORE DELETE OR UPDATE ON public.legal_acceptances FOR EACH ROW EXECUTE FUNCTION public.legal_acceptances_is_append_only();

--
-- Name: tenants trg_seed_deal_stages; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_seed_deal_stages AFTER INSERT ON public.tenants FOR EACH ROW EXECUTE FUNCTION public.seed_deal_stages();

--
-- Name: activities activities_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activities
    ADD CONSTRAINT activities_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: activities activities_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activities
    ADD CONSTRAINT activities_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE SET NULL;

--
-- Name: activity_feed activity_feed_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_feed
    ADD CONSTRAINT activity_feed_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: ai_calls ai_calls_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ai_calls
    ADD CONSTRAINT ai_calls_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: audit_logs audit_logs_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: automation_runs automation_runs_automation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_runs
    ADD CONSTRAINT automation_runs_automation_id_fkey FOREIGN KEY (automation_id) REFERENCES public.automations(id) ON DELETE CASCADE;

--
-- Name: automations automations_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automations
    ADD CONSTRAINT automations_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: automations automations_template_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automations
    ADD CONSTRAINT automations_template_id_fkey FOREIGN KEY (template_id) REFERENCES public.whatsapp_templates(id) ON DELETE SET NULL;

--
-- Name: bulk_messages bulk_messages_job_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_messages
    ADD CONSTRAINT bulk_messages_job_id_fkey FOREIGN KEY (job_id) REFERENCES public.bulk_jobs(id) ON DELETE CASCADE;

--
-- Name: chat_messages chat_messages_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.chat_messages
    ADD CONSTRAINT chat_messages_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id);

--
-- Name: consent_events consent_events_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.consent_events
    ADD CONSTRAINT consent_events_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: consent_events consent_events_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.consent_events
    ADD CONSTRAINT consent_events_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: contact_companies contact_companies_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contact_companies
    ADD CONSTRAINT contact_companies_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE CASCADE;

--
-- Name: contact_companies contact_companies_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contact_companies
    ADD CONSTRAINT contact_companies_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE CASCADE;

--
-- Name: contacts contacts_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT contacts_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: conversations conversations_assigned_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.conversations
    ADD CONSTRAINT conversations_assigned_user_id_fkey FOREIGN KEY (assigned_user_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: credit_notes credit_notes_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.credit_notes
    ADD CONSTRAINT credit_notes_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id);

--
-- Name: custom_field_definitions custom_field_definitions_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.custom_field_definitions
    ADD CONSTRAINT custom_field_definitions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: deal_attachments deal_attachments_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_attachments
    ADD CONSTRAINT deal_attachments_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: deal_attachments deal_attachments_deal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_attachments
    ADD CONSTRAINT deal_attachments_deal_id_fkey FOREIGN KEY (deal_id) REFERENCES public.deals(id) ON DELETE CASCADE;

--
-- Name: deal_attachments deal_attachments_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deal_attachments
    ADD CONSTRAINT deal_attachments_file_id_fkey FOREIGN KEY (file_id) REFERENCES public.stored_files(id) ON DELETE CASCADE;

--
-- Name: deals deals_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deals
    ADD CONSTRAINT deals_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.leads(id);

--
-- Name: deals deals_seller_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deals
    ADD CONSTRAINT deals_seller_id_fkey FOREIGN KEY (seller_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: email_templates email_templates_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_templates
    ADD CONSTRAINT email_templates_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: export_jobs export_jobs_requested_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.export_jobs
    ADD CONSTRAINT export_jobs_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: activities fk_activities_deal_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activities
    ADD CONSTRAINT fk_activities_deal_id FOREIGN KEY (deal_id) REFERENCES public.deals(id) ON DELETE SET NULL;

--
-- Name: activity_feed fk_activity_feed_tenant_id_tenants; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_feed
    ADD CONSTRAINT fk_activity_feed_tenant_id_tenants FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: bulk_jobs fk_bulk_jobs_created_by; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_jobs
    ADD CONSTRAINT fk_bulk_jobs_created_by FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: bulk_jobs fk_bulk_jobs_segment_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_jobs
    ADD CONSTRAINT fk_bulk_jobs_segment_id FOREIGN KEY (segment_id) REFERENCES public.segments(id) ON DELETE SET NULL;

--
-- Name: bulk_messages fk_bulk_messages_contact_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bulk_messages
    ADD CONSTRAINT fk_bulk_messages_contact_id FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: companies fk_companies_merged_into; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies
    ADD CONSTRAINT fk_companies_merged_into FOREIGN KEY (merged_into_id) REFERENCES public.companies(id) ON DELETE SET NULL;

--
-- Name: contacts fk_contacts_merged_into; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.contacts
    ADD CONSTRAINT fk_contacts_merged_into FOREIGN KEY (merged_into_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: deals fk_deals_contact_id_contacts; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deals
    ADD CONSTRAINT fk_deals_contact_id_contacts FOREIGN KEY (contact_id) REFERENCES public.contacts(id);

--
-- Name: deals fk_deals_stage_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.deals
    ADD CONSTRAINT fk_deals_stage_id FOREIGN KEY (stage_id) REFERENCES public.deal_stages(id) ON DELETE RESTRICT;

--
-- Name: invoice_items fk_invoice_items_price_book_item; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_items
    ADD CONSTRAINT fk_invoice_items_price_book_item FOREIGN KEY (price_book_item_id) REFERENCES public.price_book_items(id) ON DELETE SET NULL;

--
-- Name: invoices fk_invoices_document_file_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoices
    ADD CONSTRAINT fk_invoices_document_file_id FOREIGN KEY (document_file_id) REFERENCES public.stored_files(id) ON DELETE SET NULL;

--
-- Name: leads fk_leads_contact_same_tenant; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT fk_leads_contact_same_tenant FOREIGN KEY (tenant_id, contact_id) REFERENCES public.contacts(tenant_id, id);

--
-- Name: quote_items fk_quote_items_price_book_item; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_items
    ADD CONSTRAINT fk_quote_items_price_book_item FOREIGN KEY (price_book_item_id) REFERENCES public.price_book_items(id) ON DELETE SET NULL;

--
-- Name: quotes fk_quotes_supersedes_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes
    ADD CONSTRAINT fk_quotes_supersedes_id FOREIGN KEY (supersedes_id) REFERENCES public.quotes(id) ON DELETE SET NULL;

--
-- Name: followup_dismissals followup_dismissals_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup_dismissals
    ADD CONSTRAINT followup_dismissals_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;

--
-- Name: followup_dismissals followup_dismissals_dismissed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup_dismissals
    ADD CONSTRAINT followup_dismissals_dismissed_by_fkey FOREIGN KEY (dismissed_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: followup_dismissals followup_dismissals_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.followup_dismissals
    ADD CONSTRAINT followup_dismissals_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: ingest_keys ingest_keys_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.ingest_keys
    ADD CONSTRAINT ingest_keys_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: invites invites_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: invites invites_role_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invites
    ADD CONSTRAINT invites_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id) ON DELETE CASCADE;

--
-- Name: invoice_items invoice_items_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_items
    ADD CONSTRAINT invoice_items_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id);

--
-- Name: invoice_reminders invoice_reminders_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_reminders
    ADD CONSTRAINT invoice_reminders_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE CASCADE;

--
-- Name: invoice_reminders invoice_reminders_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_reminders
    ADD CONSTRAINT invoice_reminders_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id) ON DELETE CASCADE;

--
-- Name: invoice_schedule_items invoice_schedule_items_schedule_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_items
    ADD CONSTRAINT invoice_schedule_items_schedule_id_fkey FOREIGN KEY (schedule_id) REFERENCES public.invoice_schedules(id) ON DELETE CASCADE;

--
-- Name: invoice_schedule_runs invoice_schedule_runs_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_runs
    ADD CONSTRAINT invoice_schedule_runs_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id) ON DELETE SET NULL;

--
-- Name: invoice_schedule_runs invoice_schedule_runs_schedule_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedule_runs
    ADD CONSTRAINT invoice_schedule_runs_schedule_id_fkey FOREIGN KEY (schedule_id) REFERENCES public.invoice_schedules(id) ON DELETE CASCADE;

--
-- Name: invoice_schedules invoice_schedules_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedules
    ADD CONSTRAINT invoice_schedules_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE CASCADE;

--
-- Name: invoice_schedules invoice_schedules_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedules
    ADD CONSTRAINT invoice_schedules_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: invoice_schedules invoice_schedules_last_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoice_schedules
    ADD CONSTRAINT invoice_schedules_last_invoice_id_fkey FOREIGN KEY (last_invoice_id) REFERENCES public.invoices(id) ON DELETE SET NULL;

--
-- Name: invoices invoices_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.invoices
    ADD CONSTRAINT invoices_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: lead_capture_forms lead_capture_forms_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_capture_forms
    ADD CONSTRAINT lead_capture_forms_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: lead_provenance lead_provenance_imported_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_provenance
    ADD CONSTRAINT lead_provenance_imported_by_fkey FOREIGN KEY (imported_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: lead_provenance lead_provenance_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.lead_provenance
    ADD CONSTRAINT lead_provenance_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;

--
-- Name: leads leads_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.leads
    ADD CONSTRAINT leads_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: legal_acceptances legal_acceptances_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.legal_acceptances
    ADD CONSTRAINT legal_acceptances_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: mailbox_connections mailbox_connections_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_connections
    ADD CONSTRAINT mailbox_connections_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: mailbox_connections mailbox_connections_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_connections
    ADD CONSTRAINT mailbox_connections_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: mailbox_oauth_states mailbox_oauth_states_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_oauth_states
    ADD CONSTRAINT mailbox_oauth_states_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: mailbox_oauth_states mailbox_oauth_states_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mailbox_oauth_states
    ADD CONSTRAINT mailbox_oauth_states_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: message_media message_media_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_media
    ADD CONSTRAINT message_media_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.chat_messages(id) ON DELETE CASCADE;

--
-- Name: message_status message_status_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_status
    ADD CONSTRAINT message_status_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.chat_messages(id) ON DELETE CASCADE;

--
-- Name: message_tombstones message_tombstones_deleted_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.message_tombstones
    ADD CONSTRAINT message_tombstones_deleted_by_fkey FOREIGN KEY (deleted_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: messages messages_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.messages
    ADD CONSTRAINT messages_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: mfa_recovery_codes mfa_recovery_codes_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.mfa_recovery_codes
    ADD CONSTRAINT mfa_recovery_codes_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: notifications notifications_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: page_views page_views_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.page_views
    ADD CONSTRAINT page_views_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: page_views page_views_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.page_views
    ADD CONSTRAINT page_views_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE SET NULL;

--
-- Name: password_resets password_resets_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_resets
    ADD CONSTRAINT password_resets_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: payments payments_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id);

--
-- Name: platform_access_log platform_access_log_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_access_log
    ADD CONSTRAINT platform_access_log_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: platform_access_log platform_access_log_subject_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_access_log
    ADD CONSTRAINT platform_access_log_subject_tenant_id_fkey FOREIGN KEY (subject_tenant_id) REFERENCES public.tenants(id) ON DELETE SET NULL;

--
-- Name: platform_owners platform_owners_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_owners
    ADD CONSTRAINT platform_owners_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: platform_support_sessions platform_support_sessions_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_support_sessions
    ADD CONSTRAINT platform_support_sessions_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: platform_support_sessions platform_support_sessions_subject_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.platform_support_sessions
    ADD CONSTRAINT platform_support_sessions_subject_tenant_id_fkey FOREIGN KEY (subject_tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: price_book_items price_book_items_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.price_book_items
    ADD CONSTRAINT price_book_items_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: quote_items quote_items_quote_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quote_items
    ADD CONSTRAINT quote_items_quote_id_fkey FOREIGN KEY (quote_id) REFERENCES public.quotes(id) ON DELETE CASCADE;

--
-- Name: quotes quotes_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes
    ADD CONSTRAINT quotes_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE SET NULL;

--
-- Name: quotes quotes_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes
    ADD CONSTRAINT quotes_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: quotes quotes_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes
    ADD CONSTRAINT quotes_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: quotes quotes_invoice_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.quotes
    ADD CONSTRAINT quotes_invoice_id_fkey FOREIGN KEY (invoice_id) REFERENCES public.invoices(id) ON DELETE SET NULL;

--
-- Name: record_attachments record_attachments_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.record_attachments
    ADD CONSTRAINT record_attachments_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: record_attachments record_attachments_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.record_attachments
    ADD CONSTRAINT record_attachments_file_id_fkey FOREIGN KEY (file_id) REFERENCES public.stored_files(id) ON DELETE CASCADE;

--
-- Name: record_attachments record_attachments_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.record_attachments
    ADD CONSTRAINT record_attachments_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: reply_suggestions reply_suggestions_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reply_suggestions
    ADD CONSTRAINT reply_suggestions_message_id_fkey FOREIGN KEY (message_id) REFERENCES public.chat_messages(id) ON DELETE CASCADE;

--
-- Name: reports reports_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.reports
    ADD CONSTRAINT reports_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: saved_replies saved_replies_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_replies
    ADD CONSTRAINT saved_replies_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: saved_replies saved_replies_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_replies
    ADD CONSTRAINT saved_replies_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: saved_views saved_views_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.saved_views
    ADD CONSTRAINT saved_views_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: segments segments_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.segments
    ADD CONSTRAINT segments_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: sequence_runs sequence_runs_sequence_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_runs
    ADD CONSTRAINT sequence_runs_sequence_id_fkey FOREIGN KEY (sequence_id) REFERENCES public.sequences(id) ON DELETE CASCADE;

--
-- Name: sequence_steps sequence_steps_sequence_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_steps
    ADD CONSTRAINT sequence_steps_sequence_id_fkey FOREIGN KEY (sequence_id) REFERENCES public.sequences(id) ON DELETE CASCADE;

--
-- Name: sequence_steps sequence_steps_template_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequence_steps
    ADD CONSTRAINT sequence_steps_template_id_fkey FOREIGN KEY (template_id) REFERENCES public.whatsapp_templates(id) ON DELETE SET NULL;

--
-- Name: sequences sequences_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sequences
    ADD CONSTRAINT sequences_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: stock_transactions stock_transactions_product_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stock_transactions
    ADD CONSTRAINT stock_transactions_product_id_fkey FOREIGN KEY (product_id) REFERENCES public.products(id);

--
-- Name: stored_files stored_files_uploaded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stored_files
    ADD CONSTRAINT stored_files_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: tag_links tag_links_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tag_links
    ADD CONSTRAINT tag_links_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: tag_links tag_links_tag_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tag_links
    ADD CONSTRAINT tag_links_tag_id_fkey FOREIGN KEY (tag_id) REFERENCES public.tags(id) ON DELETE CASCADE;

--
-- Name: tag_links tag_links_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tag_links
    ADD CONSTRAINT tag_links_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: tags tags_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tags
    ADD CONSTRAINT tags_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: tags tags_tenant_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tags
    ADD CONSTRAINT tags_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES public.tenants(id) ON DELETE CASCADE;

--
-- Name: tasks tasks_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_contact_id_fkey FOREIGN KEY (contact_id) REFERENCES public.contacts(id) ON DELETE SET NULL;

--
-- Name: tasks tasks_conversation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_conversation_id_fkey FOREIGN KEY (conversation_id) REFERENCES public.conversations(id) ON DELETE CASCADE;

--
-- Name: tasks tasks_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: tasks tasks_deal_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_deal_id_fkey FOREIGN KEY (deal_id) REFERENCES public.deals(id) ON DELETE CASCADE;

--
-- Name: tasks tasks_lead_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_lead_id_fkey FOREIGN KEY (lead_id) REFERENCES public.leads(id) ON DELETE CASCADE;

--
-- Name: tasks tasks_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: user_sessions user_sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_sessions
    ADD CONSTRAINT user_sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;

--
-- Name: users users_role_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id);

--
-- Name: whatsapp_templates whatsapp_templates_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.whatsapp_templates
    ADD CONSTRAINT whatsapp_templates_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: workspace_modules workspace_modules_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workspace_modules
    ADD CONSTRAINT workspace_modules_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.users(id) ON DELETE SET NULL;

--
-- Name: activities; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.activities ENABLE ROW LEVEL SECURITY;

--
-- Name: activity_feed; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.activity_feed ENABLE ROW LEVEL SECURITY;

--
-- Name: ai_calls; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ai_calls ENABLE ROW LEVEL SECURITY;

--
-- Name: audit_logs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.audit_logs ENABLE ROW LEVEL SECURITY;

--
-- Name: automation_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.automation_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: automations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.automations ENABLE ROW LEVEL SECURITY;

--
-- Name: bulk_jobs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.bulk_jobs ENABLE ROW LEVEL SECURITY;

--
-- Name: bulk_messages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.bulk_messages ENABLE ROW LEVEL SECURITY;

--
-- Name: chat_messages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.chat_messages ENABLE ROW LEVEL SECURITY;

--
-- Name: companies; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.companies ENABLE ROW LEVEL SECURITY;

--
-- Name: consent_events; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.consent_events ENABLE ROW LEVEL SECURITY;

--
-- Name: platform_access_log console_only; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY console_only ON public.platform_access_log USING ((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text)) WITH CHECK ((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text));

--
-- Name: platform_support_sessions console_only; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY console_only ON public.platform_support_sessions USING ((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text)) WITH CHECK ((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text));

--
-- Name: contact_companies; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.contact_companies ENABLE ROW LEVEL SECURITY;

--
-- Name: contacts; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.contacts ENABLE ROW LEVEL SECURITY;

--
-- Name: conversation_merges; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.conversation_merges ENABLE ROW LEVEL SECURITY;

--
-- Name: conversations; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.conversations ENABLE ROW LEVEL SECURITY;

--
-- Name: credit_notes; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.credit_notes ENABLE ROW LEVEL SECURITY;

--
-- Name: custom_field_definitions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.custom_field_definitions ENABLE ROW LEVEL SECURITY;

--
-- Name: deal_attachments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.deal_attachments ENABLE ROW LEVEL SECURITY;

--
-- Name: deal_stages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.deal_stages ENABLE ROW LEVEL SECURITY;

--
-- Name: deals; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.deals ENABLE ROW LEVEL SECURITY;

--
-- Name: email_queue; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.email_queue ENABLE ROW LEVEL SECURITY;

--
-- Name: email_templates; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.email_templates ENABLE ROW LEVEL SECURITY;

--
-- Name: embeddings; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.embeddings ENABLE ROW LEVEL SECURITY;

--
-- Name: export_jobs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.export_jobs ENABLE ROW LEVEL SECURITY;

--
-- Name: followup_dismissals; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.followup_dismissals ENABLE ROW LEVEL SECURITY;

--
-- Name: idempotency_keys; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.idempotency_keys ENABLE ROW LEVEL SECURITY;

--
-- Name: ingest_keys; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ingest_keys ENABLE ROW LEVEL SECURITY;

--
-- Name: invites; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invites ENABLE ROW LEVEL SECURITY;

--
-- Name: invoice_history; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoice_history ENABLE ROW LEVEL SECURITY;

--
-- Name: invoice_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoice_items ENABLE ROW LEVEL SECURITY;

--
-- Name: invoice_reminders; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoice_reminders ENABLE ROW LEVEL SECURITY;

--
-- Name: invoice_schedule_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoice_schedule_items ENABLE ROW LEVEL SECURITY;

--
-- Name: invoice_schedule_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoice_schedule_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: invoice_schedules; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoice_schedules ENABLE ROW LEVEL SECURITY;

--
-- Name: invoices; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.invoices ENABLE ROW LEVEL SECURITY;

--
-- Name: lead_capture_forms; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.lead_capture_forms ENABLE ROW LEVEL SECURITY;

--
-- Name: lead_provenance; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.lead_provenance ENABLE ROW LEVEL SECURITY;

--
-- Name: leads; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.leads ENABLE ROW LEVEL SECURITY;

--
-- Name: ledger_entries; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.ledger_entries ENABLE ROW LEVEL SECURITY;

--
-- Name: legal_acceptances; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.legal_acceptances ENABLE ROW LEVEL SECURITY;

--
-- Name: mailbox_connections; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.mailbox_connections ENABLE ROW LEVEL SECURITY;

--
-- Name: mailbox_oauth_states; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.mailbox_oauth_states ENABLE ROW LEVEL SECURITY;

--
-- Name: message_media; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.message_media ENABLE ROW LEVEL SECURITY;

--
-- Name: message_status; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.message_status ENABLE ROW LEVEL SECURITY;

--
-- Name: message_tombstones; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.message_tombstones ENABLE ROW LEVEL SECURITY;

--
-- Name: messages; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;

--
-- Name: mfa_recovery_codes; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.mfa_recovery_codes ENABLE ROW LEVEL SECURITY;

--
-- Name: notifications; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;

--
-- Name: page_views; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.page_views ENABLE ROW LEVEL SECURITY;

--
-- Name: password_resets; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.password_resets ENABLE ROW LEVEL SECURITY;

--
-- Name: payments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.payments ENABLE ROW LEVEL SECURITY;

--
-- Name: platform_access_log; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.platform_access_log ENABLE ROW LEVEL SECURITY;

--
-- Name: platform_support_sessions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.platform_support_sessions ENABLE ROW LEVEL SECURITY;

--
-- Name: price_book_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.price_book_items ENABLE ROW LEVEL SECURITY;

--
-- Name: products; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.products ENABLE ROW LEVEL SECURITY;

--
-- Name: quote_counters; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quote_counters ENABLE ROW LEVEL SECURITY;

--
-- Name: quote_items; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quote_items ENABLE ROW LEVEL SECURITY;

--
-- Name: quotes; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.quotes ENABLE ROW LEVEL SECURITY;

--
-- Name: record_attachments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.record_attachments ENABLE ROW LEVEL SECURITY;

--
-- Name: reply_suggestions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.reply_suggestions ENABLE ROW LEVEL SECURITY;

--
-- Name: reports; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.reports ENABLE ROW LEVEL SECURITY;

--
-- Name: roles; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.roles ENABLE ROW LEVEL SECURITY;

--
-- Name: sales_targets; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.sales_targets ENABLE ROW LEVEL SECURITY;

--
-- Name: saved_replies; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.saved_replies ENABLE ROW LEVEL SECURITY;

--
-- Name: saved_views; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.saved_views ENABLE ROW LEVEL SECURITY;

--
-- Name: segments; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.segments ENABLE ROW LEVEL SECURITY;

--
-- Name: sequence_runs; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.sequence_runs ENABLE ROW LEVEL SECURITY;

--
-- Name: sequences; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.sequences ENABLE ROW LEVEL SECURITY;

--
-- Name: stock_transactions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stock_transactions ENABLE ROW LEVEL SECURITY;

--
-- Name: stored_files; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.stored_files ENABLE ROW LEVEL SECURITY;

--
-- Name: tag_links; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tag_links ENABLE ROW LEVEL SECURITY;

--
-- Name: tags; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tags ENABLE ROW LEVEL SECURITY;

--
-- Name: tasks; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tasks ENABLE ROW LEVEL SECURITY;

--
-- Name: activities tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.activities USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: activity_feed tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.activity_feed USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: ai_calls tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.ai_calls USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: audit_logs tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.audit_logs USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: automation_runs tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.automation_runs USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: automations tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.automations USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: bulk_jobs tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.bulk_jobs USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: bulk_messages tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.bulk_messages USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: chat_messages tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.chat_messages USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: companies tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.companies USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: consent_events tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.consent_events USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: contact_companies tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.contact_companies USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: contacts tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.contacts USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: conversation_merges tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.conversation_merges USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: conversations tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.conversations USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: credit_notes tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.credit_notes USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: custom_field_definitions tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.custom_field_definitions USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: deal_attachments tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.deal_attachments USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: deal_stages tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.deal_stages USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: deals tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.deals USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: email_queue tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.email_queue USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: email_templates tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.email_templates USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: embeddings tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.embeddings USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: export_jobs tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.export_jobs USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: followup_dismissals tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.followup_dismissals USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: idempotency_keys tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.idempotency_keys USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: ingest_keys tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.ingest_keys USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invites tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invites USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoice_history tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoice_history USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoice_items tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoice_items USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoice_reminders tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoice_reminders USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoice_schedule_items tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoice_schedule_items USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoice_schedule_runs tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoice_schedule_runs USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoice_schedules tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoice_schedules USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: invoices tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.invoices USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: lead_capture_forms tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.lead_capture_forms USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: lead_provenance tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.lead_provenance USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: leads tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.leads USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: ledger_entries tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.ledger_entries USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: legal_acceptances tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.legal_acceptances USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: mailbox_connections tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.mailbox_connections USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: mailbox_oauth_states tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.mailbox_oauth_states USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: message_media tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.message_media USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: message_status tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.message_status USING ((EXISTS ( SELECT 1
   FROM public.chat_messages parent_row
  WHERE (parent_row.id = message_status.message_id)))) WITH CHECK ((EXISTS ( SELECT 1
   FROM public.chat_messages parent_row
  WHERE (parent_row.id = message_status.message_id))));

--
-- Name: message_tombstones tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.message_tombstones USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: messages tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.messages USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: mfa_recovery_codes tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.mfa_recovery_codes USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: notifications tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.notifications USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: page_views tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.page_views USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: password_resets tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.password_resets USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: payments tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.payments USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: price_book_items tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.price_book_items USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: products tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.products USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: quote_counters tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.quote_counters USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: quote_items tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.quote_items USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: quotes tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.quotes USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: record_attachments tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.record_attachments USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: reply_suggestions tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.reply_suggestions USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: reports tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.reports USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: roles tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.roles USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id IS NULL) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id IS NULL) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: sales_targets tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.sales_targets USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: saved_replies tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.saved_replies USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: saved_views tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.saved_views USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: segments tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.segments USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: sequence_runs tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.sequence_runs USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: sequences tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.sequences USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: stock_transactions tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.stock_transactions USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: stored_files tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.stored_files USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: tag_links tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.tag_links USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: tags tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.tags USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: tasks tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.tasks USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: tenants tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.tenants USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: user_sessions tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.user_sessions USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: users tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.users USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: whatsapp_templates tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.whatsapp_templates USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: workspace_modules tenant_isolation; Type: POLICY; Schema: public; Owner: -
--

CREATE POLICY tenant_isolation ON public.workspace_modules USING (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer))) WITH CHECK (((NULLIF(current_setting('app.current_tenant'::text, true), ''::text) = 'bypass'::text) OR (tenant_id = (NULLIF(NULLIF(current_setting('app.current_tenant'::text, true), ''::text), 'bypass'::text))::integer)));

--
-- Name: tenants; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.tenants ENABLE ROW LEVEL SECURITY;

--
-- Name: user_sessions; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.user_sessions ENABLE ROW LEVEL SECURITY;

--
-- Name: users; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;

--
-- Name: whatsapp_templates; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.whatsapp_templates ENABLE ROW LEVEL SECURITY;

--
-- Name: workspace_modules; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.workspace_modules ENABLE ROW LEVEL SECURITY;

--
-- PostgreSQL database dump complete
--
