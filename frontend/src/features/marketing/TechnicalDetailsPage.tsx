import { useRef } from 'react'
import { EvidenceFlowCanvas } from './EvidenceFlowCanvas.tsx'
import { MarketingHeader } from './MarketingVisuals.tsx'
import {
  resetMarketingPointer,
  updateMarketingPointer,
  useDocumentMetadata,
  useMarketingMotion,
} from './useMarketingMotion.ts'
import './MarketingPage.css'

export default function TechnicalDetailsPage() {
  const surfaceRef = useRef<HTMLElement>(null)

  useMarketingMotion(surfaceRef)
  useDocumentMetadata(
    '404 · 技术文档尚未接入 · ARTIFEX',
    'ARTIFEX 技术文档入口已保留，完整技术详解将在后续接入。',
  )

  return (
    <main
      ref={surfaceRef}
      className="technology-page technology-page--unavailable"
      onPointerMove={updateMarketingPointer}
      onPointerLeave={resetMarketingPointer}
    >
      <MarketingHeader context="DOCUMENTATION" homeLink />
      <section className="technology-unavailable" aria-labelledby="technology-unavailable-title">
        <EvidenceFlowCanvas className="technology-unavailable__canvas" />
        <div className="technology-unavailable__veil" aria-hidden="true" />
        <div className="technology-unavailable__copy">
          <p>404 / DOCUMENTATION OFFLINE</p>
          <h1 id="technology-unavailable-title">技术文档，暂未接入。</h1>
          <span>入口已经保留。完整的架构、数据链路与评测说明将在后续文档版本中开放。</span>
          <small>使用左上角 ARTIFEX 标识返回首页</small>
        </div>
      </section>
    </main>
  )
}
