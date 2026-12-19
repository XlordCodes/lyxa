/**
 * The class: a surface that shows the transport's words instead of the server's.
 *
 * A request that fails arrives as an Error whose `message` is written by the
 * transport, not by the product: "Request failed with status code 400",
 * "Network Error". Reading it - or stringifying the whole error, or putting it
 * in a template literal - puts that sentence in front of a person and hides the
 * one the server wrote for them, which lives under `response.data.error.message`
 * (or the older `response.data.detail`, or the field list on a 422).
 *
 * This rule bans the ACCESS rather than one spelling of it, so the evasions a
 * careful developer writes next are covered: `err.message`, `err?.message`,
 * `err["message"]`, `(err as any).message`, `String(e)`, and `${err}` in a
 * template. A grep for `.message` catches two of those. A rule that reads the
 * type catches all of them, because it asks what the value is rather than what
 * the text looks like.
 *
 * The reader that is allowed to look is lib/pagination.ts errorMessage(); it is
 * exempted in eslint.config.js, as is the render-error boundary, whose errors
 * are React's own and were never a request a server answered.
 *
 * One thing this rule cannot see, and the grep test in
 * src/lib/no-transport-words.test.ts is kept as the cheap first net for it: a
 * file that does not parse is never linted, so neither check can speak about it.
 * The gate's frontend build is what catches that, which is why it is a slice.
 */

const TRANSPORT_TYPES = new Set([
  'Error',
  'AxiosError',
  'any',
  'unknown',
  'never',
])

function typeName(type) {
  if (!type) return ''
  const symbol = type.getSymbol?.() ?? type.aliasSymbol
  const name = symbol?.getName?.() ?? ''
  // AxiosError<T> keeps its name on the symbol; a union or intersection has
  // none, so each part is asked separately by the caller.
  if (name) return name
  return type.isUnion?.() ? '' : ''
}

// TypeFlags.Any and TypeFlags.Unknown. A value the compiler cannot name is the
// most dangerous one to read a sentence off: it is what a catch parameter is,
// what an untyped promise rejects with, and what `as any` produces.
const FLAG_ANY = 1
const FLAG_UNKNOWN = 2

function isBareUnknown(type) {
  if (!type) return false
  return Boolean(type.flags & (FLAG_ANY | FLAG_UNKNOWN))
}

function isTransportValue(type) {
  if (!type) return false
  if (type.flags & (FLAG_ANY | FLAG_UNKNOWN)) return true
  if (type.isUnion?.()) return type.types.some(isTransportValue)
  if (type.isIntersection?.()) return type.types.some(isTransportValue)
  return TRANSPORT_TYPES.has(typeName(type))
}

const MESSAGE =
  'This reads the error transport\'s own words ("Request failed with status code 400") instead of the sentence the server wrote. Use errorMessage() from \'@/lib/pagination\'.'

export default {
  meta: {
    type: 'problem',
    docs: {
      description:
        'A failure shown to a person comes from the server, never from the transport',
    },
    schema: [],
    messages: { transport: MESSAGE },
  },

  create(context) {
    const services = context.sourceCode?.parserServices
    if (!services?.program) return {}
    const typeAt = (node) => services.getTypeAtLocation(node)

    // The rule is not a list of names. It asks one question of every read: is
    // this value the thing a server answered, or is it something the compiler
    // can name? A caught value, a rejection parameter, an `as any`, a
    // destructured binding - the name is irrelevant, and so is whether the read
    // is a member expression at all.
    const UNNAMED = 1 | 2 // TypeFlags.Any | TypeFlags.Unknown

    function isUnnamed(type) {
      return Boolean(type && type.flags & UNNAMED)
    }

    function isErrorNamed(type) {
      if (!type) return false
      if (type.isUnion?.()) return type.types.some(isErrorNamed)
      if (type.isIntersection?.()) return type.types.some(isErrorNamed)
      const symbol = type.getSymbol?.() ?? type.aliasSymbol
      const name = symbol?.getName?.() ?? ''
      return name === 'Error' || name === 'AxiosError' || name.endsWith('Error')
    }

    function isTransport(type) {
      return isUnnamed(type) || isErrorNamed(type)
    }

    // (err as { message: string }) is a cast away from a transport value, and
    // that is what the cast is for: the read is still of the error.
    function castFromTransport(node) {
      return node.type === 'TSAsExpression' && isTransport(typeAt(node.expression))
    }

    // A caught value is `unknown` in a strict project, and so is a map entry or
    // a header. The type cannot tell them apart, so for the stringifying shapes
    // the catch clause is what does - by position, not by name.
    const caught = new Set()

    function isCaughtValue(node) {
      if (node.type !== 'Identifier') return false
      return caught.has(node.name)
    }

    // A value typed any is ordinary in this codebase and dangerous on a screen:
    // `const err: any = e; String(err)` puts "Error: Request failed with status
    // code 400" in front of a person, and a type annotation is not evidence that
    // it cannot. So the stringifying shapes count any-typed values as transport
    // values inside the UI paths, where a person reads the result.
    //
    // This was scoped narrower once, on the argument that String(someUnknownField)
    // is ordinary code. It is - in a repository, and not on a screen. Widening it
    // surfaced eleven places rendering untyped API data; each was typed at its
    // source rather than cast, which is the point of the rule.
    const UI = /[\\/](pages|components|hooks)[\\/]/
    const inUi = UI.test(context.filename ?? context.getFilename?.() ?? '')

    function stringifiesTransport(node) {
      const type = typeAt(node)
      if (isErrorNamed(type) || castFromTransport(node) || isCaughtValue(node)) return true
      return inUi && isUnnamed(type)
    }

    function report(node) {
      context.report({ node, messageId: 'transport' })
    }

    return {
      CatchClause(node) {
        if (node.param?.type === 'Identifier') caught.add(node.param.name)
      },
      'CatchClause:exit'(node) {
        if (node.param?.type === 'Identifier') caught.delete(node.param.name)
      },

      // err.message, err?.message, (err as any).message, (err as {message}).message
      "MemberExpression[property.name='message']"(node) {
        const type = typeAt(node.object)
        if (isTransport(type) || castFromTransport(node.object)) report(node)
      },

      // err["message"]
      'MemberExpression[computed=true]'(node) {
        const key = node.property
        if (key.type !== 'Literal' || key.value !== 'message') return
        const type = typeAt(node.object)
        if (isTransport(type) || castFromTransport(node.object)) report(node)
      },

      // const { message } = err  /  catch ({ message }) { ... }
      'ObjectPattern > Property[key.name="message"]'(node) {
        const pattern = node.parent
        const declarator = pattern?.parent
        if (declarator?.type === 'VariableDeclarator') {
          if (isTransport(typeAt(declarator.init)) || castFromTransport(declarator.init)) {
            report(node)
          }
          return
        }
        // A catch clause's own destructuring: catch ({ message }) - there is no
        // type to ask, and it is always a thrown value.
        if (pattern?.parent?.type === 'CatchClause') report(node)
      },

      // String(e), (err as Error).toString()
      "CallExpression[callee.name='String']"(node) {
        const argument = node.arguments[0]
        if (!argument) return
        if (stringifiesTransport(argument)) report(node)
      },
      "CallExpression[callee.property.name='toString']"(node) {
        if (stringifiesTransport(node.callee.object)) report(node)
      },

      // JSON.stringify(err) - the whole object, serialised, straight onto a
      // screen or into a toast.
      "CallExpression[callee.object.name='JSON'][callee.property.name='stringify']"(node) {
        const argument = node.arguments[0]
        if (argument && stringifiesTransport(argument)) report(node)
      },

      // `${err}` inside a sentence
      'TemplateLiteral > .expressions'(node) {
        if (stringifiesTransport(node)) report(node)
      },
    }
  },
}
