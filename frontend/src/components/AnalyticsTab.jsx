import { useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer,
  PieChart, Pie, Cell, LineChart, Line, CartesianGrid,
} from 'recharts'

import { apiFetch } from '../lib/api'
const API = ''

const CAT_COLORS = {
  billing:     '#f59e0b',
  support:     '#38bdf8',
  sales:       '#34d399',
  complaint:   '#f87171',
  document:    '#a78bfa',
  unknown:     '#4a6075',
  partnership: '#2dd4bf',
}

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="bg-s2 border border-b2 rounded-lg px-3 py-2 text-xs font-mono">
      {label && <p className="text-muted mb-1">{label}</p>}
      {payload.map((p, i) => (
        <p key={i} style={{ color: p.color }}>{p.name}: {p.value}</p>
      ))}
    </div>
  )
}

export default function AnalyticsTab({ businessId }) {
  const [data, setData]     = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]   = useState(null)

  useEffect(() => {
    apiFetch(`${API}/api/analytics/${businessId}`)
      .then(r => { if (!r.ok) throw new Error(`${r.status}`); return r.json() })
      .then(d => { setData(d); setLoading(false) })
      .catch(e => { setError(e.message); setLoading(false) })
  }, [businessId])

  if (loading) return (
    <div className="flex items-center justify-center py-16">
      <div className="flex gap-1">
        {[0,1,2].map(i => (
          <motion.div key={i} animate={{ scaleY: [1,2,1] }}
            transition={{ repeat: Infinity, duration: 0.8, delay: i*0.15 }}
            className="w-1 h-3 bg-cyan rounded-full origin-bottom" />
        ))}
      </div>
    </div>
  )

  if (error) return <p className="font-mono text-[9px] text-red text-center py-8">{error}</p>
  if (!data)  return null

  const autoRate = data.total > 0
    ? Math.round((data.auto_handled / data.total) * 100)
    : 0

  // Category pie data
  const categoryData = Object.entries(data.by_category || {}).map(([name, v]) => ({
    name: name.toUpperCase(),
    value: v.total,
    color: CAT_COLORS[name] || '#4a6075',
  }))

  // Urgency bar data
  const urgencyData = (data.urgency_dist || []).map(u => ({
    name: `U${u.urgency}`,
    total: u.total,
  }))

  // Daily volume
  const volumeData = (data.daily_volume || []).map(d => ({
    date: d.date.slice(5),  // MM-DD
    auto: d.auto,
    review: d.review,
    total: d.total,
  }))

  return (
    <div className="space-y-4">

      {/* KPI row */}
      <div className="grid grid-cols-2 gap-3">
        {[
          { label: 'TOTAL',      value: data.total,         color: 'text-text'  },
          { label: 'AUTO RATE',  value: `${autoRate}%`,     color: 'text-green' },
          { label: 'AVG QUALITY',value: `${Math.round((data.avg_quality||0)*100)}%`, color: 'text-cyan' },
          { label: 'IN QUEUE',   value: data.pending_human, color: 'text-amber' },
        ].map((k, i) => (
          <motion.div
            key={k.label}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: i * 0.07 }}
            className="rounded-xl border border-b1 bg-s1/80 px-4 py-3"
          >
            <p className={`font-mono text-2xl font-semibold ${k.color}`}>{k.value}</p>
            <p className="font-mono text-[8px] tracking-widest text-muted mt-0.5">{k.label}</p>
          </motion.div>
        ))}
      </div>

      {/* Automation bar */}
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        transition={{ delay: 0.2 }}
        className="rounded-xl border border-b1 bg-s1/80 p-4"
      >
        <div className="flex items-center justify-between mb-2">
          <p className="font-mono text-[8px] tracking-widest text-muted">AUTOMATION RATE</p>
          <p className="font-mono text-sm font-semibold text-green">{autoRate}%</p>
        </div>
        <div className="h-1.5 bg-b2 rounded-full overflow-hidden">
          <motion.div
            initial={{ width: 0 }}
            animate={{ width: `${autoRate}%` }}
            transition={{ duration: 1, ease: [0.16, 1, 0.3, 1] }}
            className="h-full bg-gradient-to-r from-teal to-green rounded-full"
          />
        </div>
      </motion.div>

      {/* Category breakdown */}
      {categoryData.length > 0 && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.25 }}
          className="rounded-xl border border-b1 bg-s1/80 p-4"
        >
          <p className="font-mono text-[8px] tracking-widest text-muted mb-3">BY CATEGORY</p>
          <div className="flex items-center gap-4">
            <ResponsiveContainer width="50%" height={120}>
              <PieChart>
                <Pie
                  data={categoryData}
                  cx="50%" cy="50%"
                  innerRadius={30} outerRadius={50}
                  dataKey="value"
                  strokeWidth={0}
                >
                  {categoryData.map((entry, i) => (
                    <Cell key={i} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip content={<CustomTooltip />} />
              </PieChart>
            </ResponsiveContainer>
            <div className="flex-1 space-y-1.5">
              {categoryData.map(cat => (
                <div key={cat.name} className="flex items-center gap-2">
                  <div className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: cat.color }} />
                  <span className="font-mono text-[9px] text-text flex-1">{cat.name}</span>
                  <span className="font-mono text-[9px] text-muted">{cat.value}</span>
                </div>
              ))}
            </div>
          </div>
        </motion.div>
      )}

      {/* Daily volume */}
      {volumeData.length > 0 && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.3 }}
          className="rounded-xl border border-b1 bg-s1/80 p-4"
        >
          <p className="font-mono text-[8px] tracking-widest text-muted mb-3">DAILY VOLUME</p>
          <ResponsiveContainer width="100%" height={100}>
            <BarChart data={volumeData} barSize={8}>
              <XAxis dataKey="date" tick={{ fontSize: 8, fill: '#4a6075', fontFamily: 'IBM Plex Mono' }} axisLine={false} tickLine={false} />
              <Tooltip content={<CustomTooltip />} />
              <Bar dataKey="auto"   fill="#34d399" radius={[2,2,0,0]} name="Auto"   />
              <Bar dataKey="review" fill="#f59e0b" radius={[2,2,0,0]} name="Review" />
            </BarChart>
          </ResponsiveContainer>
        </motion.div>
      )}

      {/* Urgency distribution */}
      {urgencyData.length > 0 && (
        <motion.div
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.35 }}
          className="rounded-xl border border-b1 bg-s1/80 p-4"
        >
          <p className="font-mono text-[8px] tracking-widest text-muted mb-3">URGENCY DISTRIBUTION</p>
          <ResponsiveContainer width="100%" height={80}>
            <BarChart data={urgencyData} barSize={16}>
              <XAxis dataKey="name" tick={{ fontSize: 8, fill: '#4a6075', fontFamily: 'IBM Plex Mono' }} axisLine={false} tickLine={false} />
              <Tooltip content={<CustomTooltip />} />
              <Bar dataKey="total" radius={[3,3,0,0]} name="Items">
                {urgencyData.map((_, i) => (
                  <Cell key={i} fill={['#34d399','#2dd4bf','#f59e0b','#f87171','#ef4444'][i] || '#38bdf8'} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </motion.div>
      )}

    </div>
  )
}
