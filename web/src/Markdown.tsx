import { lazy, Suspense } from 'react'
import type { Options } from 'react-markdown'

type Props = Pick<Options, 'components' | 'children' | 'urlTransform'>

const plain = ({ children }: Props) => <div className="plain">{children}</div>
const Renderer = lazy(async () => {
  // The graph and the governance dashboard don't need a Markdown parser.
  try {
    const [{ default: Markdown }, { default: gfm }] = await Promise.all([
      import('react-markdown'),
      import('remark-gfm'),
    ])
    return {
      default: (props: Props) => <Markdown {...props} remarkPlugins={[gfm]} skipHtml />,
    }
  } catch {
    // An already open window can outlive the versioned asset during an upgrade.
    return { default: plain }
  }
})

export default function Markdown(props: Props) {
  return (
    <Suspense fallback={plain(props)}>
      <Renderer {...props} />
    </Suspense>
  )
}
