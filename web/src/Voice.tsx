import { useEffect, useId, useRef, useState } from 'react'
import { LoaderCircle, Mic, Square, X } from 'lucide-react'
import { err, request } from './shared'
import './voice.css'

type Phase = 'idle' | 'request' | 'record' | 'decode'
type Session = { cancel: () => void; finish?: () => void }
type VoiceEvent = { id: string; stage: 'start' | 'partial' | 'result' | 'error'; text: string }

export function VoiceButton({
  whisper,
  disabled,
  input,
  active,
}: {
  whisper: boolean
  disabled?: boolean
  input: (text: string) => void
  active: (busy: boolean) => void
}) {
  const [phase, setPhase] = useState<Phase>('idle')
  const [error, fail] = useState('')
  const [partial, show] = useState('')
  const [seconds, elapsed] = useState(0)
  const session = useRef<Session | undefined>(undefined)
  const id = useId()
  const desktop = document.documentElement.dataset.native === 'mac'
  const [system, selectSystem] = useState(false)
  const canRecord = !!(window.MediaRecorder && navigator.mediaDevices?.getUserMedia)
  const native = desktop && (!whisper || !canRecord || system)
  const engine = native ? '系统离线听写' : whisper ? '本机 Whisper' : '需要本机语音组件'

  function end(error = '', text = '') {
    if (!session.current) return
    const current = session.current
    session.current = undefined
    current.cancel()
    active(false)
    setPhase('idle')
    fail(error)
    show('')
    if (text.trim()) input(text.trim())
  }
  function finish() {
    if (phase !== 'record') return
    setPhase('decode')
    session.current?.finish?.()
  }
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key === 'Escape' && session.current) {
        e.preventDefault()
        e.stopPropagation()
        end()
      }
    }
    const hide = () => {
      if (document.hidden) end()
    }
    window.addEventListener('keydown', key, true)
    const stop = () => end()
    window.addEventListener('jarvis-hide', stop)
    document.addEventListener('visibilitychange', hide)
    return () => {
      window.removeEventListener('keydown', key, true)
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('jarvis-hide', stop)
      end()
    }
  }, [])
  useEffect(() => {
    if (disabled) end()
  }, [disabled])
  useEffect(() => {
    if (phase === 'idle') return
    if (phase === 'record') {
      const start = Date.now()
      const timer = setInterval(() => {
        const s = Math.floor((Date.now() - start) / 1000)
        elapsed(s)
        if (s >= 60) finish()
      }, 250)
      return () => clearInterval(timer)
    }
    const timeout = setTimeout(
      () => end('未收到响应，请检查麦克风权限和本机语音组件。'),
      phase === 'request' ? 45000 : 70000,
    )
    return () => clearTimeout(timeout)
  }, [phase])
  async function begin() {
    if (session.current || disabled) return
    fail('')
    if (!native && !whisper) {
      fail('请在 Mac 桌面端使用系统听写，或配置本机 Whisper 语音扩展。')
      return
    }
    setPhase('request')
    active(true)
    elapsed(0)
    if (native) {
      const listen = (event: Event) => {
        const info = (event as CustomEvent<VoiceEvent>).detail
        if (info?.id !== id) return
        if (info.stage === 'start') setPhase('record')
        if (info.stage === 'partial') show(info.text)
        if (info.stage === 'result') end('', info.text)
        if (info.stage === 'error') end(info.text)
      }
      window.addEventListener('jarvis-speech', listen)
      session.current = {
        finish: () => window.dispatchEvent(new Event('jarvis-end-speech')),
        cancel: () => {
          window.removeEventListener('jarvis-speech', listen)
          window.dispatchEvent(new Event('jarvis-cancel-speech'))
        },
      }
      return
    }
    const abort = new AbortController()
    let stream: MediaStream | undefined
    const current: Session = {
      cancel: () => {
        abort.abort()
        stream?.getTracks().forEach((t) => t.stop())
      },
    }
    session.current = current
    try {
      const type = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm'].find((t) =>
        window.MediaRecorder?.isTypeSupported(t),
      )
      if (!type || !navigator.mediaDevices?.getUserMedia)
        throw Error('浏览器不支持录音，请在 Mac 客户端使用语音输入。')
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1 },
        video: false,
      })
      if (session.current !== current) {
        current.cancel()
        return
      }
      const recorder = new MediaRecorder(stream, { mimeType: type, audioBitsPerSecond: 64000 })
      const blobs: Blob[] = []
      recorder.ondataavailable = (e) => {
        if (e.data.size) blobs.push(e.data)
      }
      recorder.onerror = () => {
        if (session.current === current) end('录音中断，请重新输入。')
      }
      recorder.onstop = async () => {
        stream?.getTracks().forEach((t) => t.stop())
        if (session.current !== current) return
        setPhase('decode')
        try {
          const blob = new Blob(blobs, { type })
          if (!blob.size) throw Error('未收到录音，请检查输入设备。')
          const response = await request('dictate', blob, 'POST', abort.signal)
          const result: { text: string } = await response.json()
          if (session.current === current) end('', result.text)
        } catch (e) {
          if (session.current === current) end(err(e))
        }
      }
      current.finish = () => {
        if (recorder.state === 'recording') recorder.stop()
      }
      recorder.start()
      setPhase('record')
    } catch (e) {
      if (session.current === current)
        end(
          e instanceof DOMException
            ? '无法使用麦克风，请在系统隐私设置或浏览器中允许访问。'
            : err(e),
        )
    }
  }
  const recording = phase === 'record'
  const label =
    phase === 'request'
      ? '等待麦克风权限'
      : phase === 'decode'
        ? '正在本机转写'
        : partial || '正在听'
  return (
    <div className="voice-input">
      {phase === 'idle' ? (
        <button
          type="button"
          className="icon voice-mic"
          data-host={native ? 'voice' : undefined}
          data-voice={id}
          aria-label="语音输入"
          disabled={disabled}
          title={engine + ' · 只填入草稿，最多 60 秒'}
          onClick={begin}
        >
          <Mic size={18} />
        </button>
      ) : (
        <div className="voice-live" data-unsaved>
          <div role="status">
            {recording ? (
              <>
                <i />
                <i />
                <i />
                <i />
                <i />
              </>
            ) : (
              <LoaderCircle size={14} />
            )}
            <span>{label}</span>
            {recording && <time>{seconds}s</time>}
          </div>
          {recording && (
            <button
              type="button"
              className="icon"
              onClick={finish}
              title="停止并转写"
              aria-label="停止并转写"
            >
              <Square size={13} fill="currentColor" />
            </button>
          )}
          <button
            type="button"
            className="icon"
            onClick={() => end()}
            title="取消语音"
            aria-label="取消语音"
          >
            <X size={15} />
          </button>
        </div>
      )}
      {error && (
        <div className="voice-error" role="alert">
          <div>
            {error}
            {desktop && whisper && canRecord && (
              <button
                className="textbtn"
                type="button"
                onClick={() => {
                  selectSystem(!system)
                  fail('')
                }}
              >
                切换到{system ? '本机 Whisper' : '系统离线听写'}后重试
              </button>
            )}
          </div>
          <button className="icon" type="button" aria-label="关闭语音提示" onClick={() => fail('')}>
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  )
}
