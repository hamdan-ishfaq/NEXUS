import DocumentIntelligence from '../components/DocumentIntelligence'
import KBPanel from '../components/KBPanel'
import { PageHead } from '../components/ui'

export default function DocumentsPage({ businessId, onAdded, onPdfDone }) {
  return (
    <>
      <PageHead title="Documents">Replies are written from these. Add what your team already tells customers.</PageHead>
      <div className="space-y-4">
        <KBPanel businessId={businessId} onAdded={onAdded} />
        <DocumentIntelligence businessId={businessId} onComplete={onPdfDone} />
      </div>
    </>
  )
}
