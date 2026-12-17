import { useRef, useEffect, useState } from 'react'
import { ImageIcon, LoaderCircle } from 'lucide-react'
import { request, type Note } from './shared'

export const sourcePhoto = (n: Note) =>
  n.type === 'source' && /\.(png|jpe?g|webp|gif|tiff?)$/i.test(n.filename || '')
export const photoPath = (n: Note) => 'notes/' + n.id + '/preview?expected=' + n.sha256
export function Thumbnail({
  src,
  name,
  large = false,
}: {
  src: string
  name: string
  large?: boolean
}) {
  const [url, set] = useState('')
  const [error, fail] = useState('')
  const ref = useRef<HTMLSpanElement>(null)
  useEffect(() => {
    const controller = new AbortController()
    set('')
    fail('')
    let blob = ''
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting) return
        observer.disconnect()
        request(src, undefined, 'GET', controller.signal)
          .then((r) => r.blob())
          .then((b) => {
            if (controller.signal.aborted) return
            blob = URL.createObjectURL(b)
            set(blob)
          })
          .catch(() => {
            if (!controller.signal.aborted) fail('图片不可用')
          })
      },
      { rootMargin: '200px' },
    )
    observer.observe(ref.current!)
    return () => {
      controller.abort()
      observer.disconnect()
      if (blob) URL.revokeObjectURL(blob)
    }
  }, [src])
  return (
    <span ref={ref} className={large ? 'photo' : 'thumb'} title={error || name}>
      {url ? (
        <img src={url} alt={name} />
      ) : error ? (
        <ImageIcon />
      ) : (
        <LoaderCircle className="picker-spin" size={15} />
      )}
      {large && error}
    </span>
  )
}
