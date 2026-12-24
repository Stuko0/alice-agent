const TAGS = ['think', 'reasoning', 'thinking', 'thought', 'REASONING_SCRATCHPAD'] as const

export interface SplitReasoning {
  reasoning: string
  text: string
}

// Compiling RegExp objects on every streaming frame (10 per call) was pure
// churn; the pattern depends only on the tag and whether it is paired.
const _REGEX_CACHE = new Map<string, RegExp>()
function reasoningRegex(tag: string, paired: boolean): RegExp {
  const key = `${paired ? 'p' : 'u'}:${tag}`
  let re = _REGEX_CACHE.get(key)
  if (!re) {
    re = paired
      ? new RegExp(`<${tag}>([\\s\\S]*?)</${tag}>\\s*`, 'gi')
      : new RegExp(`^\\s*<${tag}>([\\s\\S]*)$`, 'i')
    _REGEX_CACHE.set(key, re)
  }
  // Global regexes keep lastIndex state across replace() calls; reset it.
  re.lastIndex = 0
  return re
}

export function splitReasoning(input: string): SplitReasoning {
  let text = input
  const reasoning: string[] = []

  for (const tag of TAGS) {
    const paired = reasoningRegex(tag, true)
    text = text.replace(paired, (_m, inner: string) => {
      const trimmed = inner.trim()

      if (trimmed) {
        reasoning.push(trimmed)
      }

      return ''
    })

    // Anchor to start-of-input so a literal `<think>` mid-prose (model quoting
    // the word, code blocks containing the tag, etc.) doesn't eat every
    // paragraph after it. Real unclosed reasoning blocks always lead the
    // message — that's how reasoning models stream. See test
    // "does not strip trailing prose after a stray mid-text <think> mention".
    const unclosed = reasoningRegex(tag, false)
    text = text.replace(unclosed, (_m, inner: string) => {
      const trimmed = inner.trim()

      if (trimmed) {
        reasoning.push(trimmed)
      }

      return ''
    })
  }

  return {
    reasoning: reasoning.join('\n\n').trim(),
    text: text.trim()
  }
}

export const hasReasoningTag = (input: string) => {
  for (const tag of TAGS) {
    if (input.includes(`<${tag}>`)) {
      return true
    }
  }

  return false
}
