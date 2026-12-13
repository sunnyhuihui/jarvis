import { Library, Monitor } from 'lucide-react'
// Lobe Icons, bundled locally. See public/LOBE_ICONS_LICENSE.txt.
import claude from './model-logos/claude-color.svg'
import codex from './model-logos/codex-color.svg'
import deepseek from './model-logos/deepseek-color.svg'
import doubao from './model-logos/doubao-color.svg'
import gemini from './model-logos/gemini-color.svg'
import grok from './model-logos/grok.svg'
import hunyuan from './model-logos/hunyuan-color.svg'
import kimi from './model-logos/kimi-color.svg'
import minimax from './model-logos/minimax-color.svg'
import openai from './model-logos/openai.svg'
import qwen from './model-logos/qwen-color.svg'
import workbuddy from './model-logos/workbuddy-color.svg'
import zhipu from './model-logos/zhipu-color.svg'

const modelBrands: [RegExp, string][] = [
  [/claude|sonnet|opus|haiku/i, claude],
  [/gpt|openai/i, openai],
  [/gemini/i, gemini],
  [/deepseek/i, deepseek],
  [/kimi|moonshot/i, kimi],
  [/qwen|qwq/i, qwen],
  [/minimax/i, minimax],
  [/glm|zhipu/i, zhipu],
  [/hunyuan/i, hunyuan],
  [/doubao/i, doubao],
  [/grok/i, grok],
]

export function ModelLogo({
  provider,
  model = '',
  size = 18,
}: {
  provider: string
  model?: string
  size?: number
}) {
  const props = { className: 'model-logo', width: size, height: size, 'aria-hidden': true }
  if (provider === 'extract') return <Library {...props} />
  if (provider === 'codex') return <img {...props} src={codex} alt="" />
  if (provider === 'deepseek') return <img {...props} src={deepseek} alt="" />
  if (provider === 'workbuddy') {
    const src = modelBrands.find(([pattern]) => pattern.test(model))?.[1] ?? workbuddy
    return <img {...props} src={src} alt="" />
  }
  return <Monitor {...props} />
}
