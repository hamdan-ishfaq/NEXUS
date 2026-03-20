import { useState, useEffect } from 'react'
import { motion } from 'framer-motion'
import {
  PieChart, Pie, Cell, Tooltip, ResponsiveContainer,
  BarChart, Bar, XAxis, YAxis, CartesianGrid,
  LineChart, Line,
} from 'recharts'

const API = 'http://172.25.20.210:8002'

const CATEGORY_COLORS = {
  billing:     '#38bdf8',
  support:     '#2dd4bf',
  complaint:   '#f87171',
  sales:       '#34d399',
  document:    '#a78bfa',
  partnership: '#f59e0b',
  unknown:     '#4a6075',
}

function StatCard({ label, value, sub, color }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="rounded-xl border border-b1 bg-s1/80 p-4"
    >
      <p className="font-mono text-[8px] tracking-widest text-muted mb-1">{label}</p>
      <p className={`font-mono text-2xl font-semibold ${color}`}>{value}</p>
      {sub && <p className="font-mono text-[8px] text-muted mt-1">{sub}</p>}
    </motion.div>
  )
}

const CustomTooltip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null
  return (
    <div className="rounded-lg border border-b2 bg-s2 px-3 py-2 shadow-xl">
      {label && <p className="font-mono text-[8px] text-muted mb-1">{label}</p>}
      {payload.map((p, i) => (
        <p key={i} className="font-mono text-[10px]" style={{ color: p.color || p.fill }}>
          {p.name}: {p.value}
        </p>
      ))}
    </div>
  )
}

export default function Analytics({ businessId }) {
  const [data, setData]       = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError]     = useState(null)

  console.log('[Analytics] businessId:', businessId)
  useEffect(() => {
    const load = async () => {
      try {
        const bid = businessId || '596b7987-7670-4c70-a442-9efedce40f63'
        const r = await fetch(`${API}/api/analytics/${bid}`)
        if (!r.ok) throw new Error(`${r.status}`)
        setData(await r.json())
        setLoading(false)
      } catch (e) {
        setError(e.message)
        setLoading(false)
      }
    }
    load()
    const id = setInterval(load, 30000)
    return () => clearInterval(id)
  }, [businessId])

  if (loading) return (
    <div className="flex items-center justify-center py-16">
      <div className="flex gap-1">
        {[0,1,2].map(i => (
          <motion.div key={i} animate={{ scaleY: [1,2,1] }}
            transition={{ repeat: Infinity, duration: 0.8, delay: i*0.15 }}
            className="w-1 h-3 bg-cyan/40 rounded-full origin-bottom" />
        ))}
      </div>
    </div>
  )

  if (error) return (
    <div className="rounded-xl border border-red/20 bg-red/5 p-4">
      <p className="font-mono text-[9px] text-red">Analytics unavailable: {error}</p>
    </div>
  )

  if (!data) return null

  const automationRate = data.total > 0
    ? Math.round((data.auto_handled / data.total) * 100)
    : 0

  const categoryData = Object.entries(data.by_category || {}).map(([cat, stats]) => ({
    name:    cat,
    value:   stats.total,
    auto:    stats.auto,
    review:  stats.review,
    quality: Math.round((stats.avg_quality || 0) * 100),
    color:   CATEGORY_COLORS[cat] || '#4a6075',
  })).sort((a, b) => b.value - a.value)

  const qualityData = categoryData.map(c => ({
    name:    c.name,
    quality: c.quality,
    fill:    c.color,
  }))

  const volumeData = (data.daily_volume || []).map(d => ({
    date:   d.date?.slice(5) || '',
    total:  d.total,
    auto:   d.auto,
    review: d.review,
  }))

  const urgencyData = (data.urgency_dist || []).map(u => ({
    name:  `U${u.urgency}`,
    total: u.total,
  }))

  return (
    <div className="space-y-4">
      {/* Header */}
      <div className="flex items-center justify-between">
        <p className="font-mono text-[9px] tracking-widest text-muted uppercase">
          Voice of Customer
        </p>
        <div className="flex items-center gap-1.5">
          <div className="w-1.5 h-1.5 rounded-full bg-green animate-pulse" />
          <span className="font-mono text-[8px] text-muted">30s refresh</span>
        </div>
      </div>

      {/* KPI row */}
      <div className="grid grid-cols-2 gap-3">
        <StatCard label="TOTAL PROCESSED" value={data.total}
          sub="all time" color="text-cyan" />
        <StatCard label="AUTOMATION RATE" value={`${automationRate}%`}
          sub={`${data.auto_handled} auto-handled`} color="text-green" />
        <StatCard label="AVG QUALITY" value={`${Math.round((data.avg_quality || 0) * 100)}%`}
          sub="across all items" color="text-teal" />
        <StatCard label="NEEDS REVIEW" value={data.pending_human}
          sub="awaiting approval" color="text-amber" />
      </div>

      {/* Category breakdown */}
      {categoryData.length > 0 && (
        <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
          <div className="px-4 py-3 border-b border-b1">
            <p className="font-mono text-[9px] tracking-widest text-muted">CATEGORY BREAKDOWN</p>
          </div>
          <div className="p-4 flex gap-4 items-center">
            <ResponsiveContainer width="45%" height={150}>
              <PieChart>
                <Pie data={categoryData} cx="50%" cy="50%"
                  innerRadius={40} outerRadius={65}
                  paddingAngle={3} dataKey="value">
                  {categoryData.map((e, i) => (
                    <Cell key={i} fill={e.color} opacity={0.85} />
                  ))}
                </Pie>
                <Tooltip content={<CustomTooltip />} />
              </PieChart>
            </ResponsiveContainer>
            <div className="flex-1 space-y-2">
              {categoryData.map((cat, i) => (
                <div key={i} className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <div className="w-1.5 h-1.5 rounded-full shrink-0"
                      style={{ background: cat.color }} />
                    <span className="font-mono text-[9px] text-muted2 capitalize">{cat.name}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[9px] text-text">{cat.value}</span>
                    <span className="font-mono text-[8px] text-muted">
                      {cat.value > 0 ? Math.round((cat.auto / cat.value) * 100) : 0}% auto
                    </span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Quality by category */}
      {qualityData.length > 0 && (
        <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
          <div className="px-4 py-3 border-b border-b1">
            <p className="font-mono text-[9px] tracking-widest text-muted">QUALITY BY CATEGORY</p>
          </div>
          <div className="p-4">
            <ResponsiveContainer width="100%" height={130}>
              <BarChart data={qualityData} barSize={20}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e2530" vertical={false} />
                <XAxis dataKey="name"
                  tick={{ fill: '#4a6075', fontSize: 9, fontFamily: 'IBM Plex Mono' }}
                  axisLine={false} tickLine={false} />
                <YAxis domain={[0, 100]}
                  tick={{ fill: '#4a6075', fontSize: 9, fontFamily: 'IBM Plex Mono' }}
                  axisLine={false} tickLine={false}
                  tickFormatter={v => `${v}%`} />
                <Tooltip content={<CustomTooltip />} />
                <Bar dataKey="quality" name="Quality %" radius={[3,3,0,0]}>
                  {qualityData.map((e, i) => (
                    <Cell key={i} fill={e.fill} opacity={0.8} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Volume over time */}
      {volumeData.length > 0 && (
        <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
          <div className="px-4 py-3 border-b border-b1">
            <p className="font-mono text-[9px] tracking-widest text-muted">VOLUME — LAST 14 DAYS</p>
          </div>
          <div className="p-4">
            <ResponsiveContainer width="100%" height={130}>
              <LineChart data={volumeData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e2530" vertical={false} />
                <XAxis dataKey="date"
                  tick={{ fill: '#4a6075', fontSize: 9, fontFamily: 'IBM Plex Mono' }}
                  axisLine={false} tickLine={false} />
                <YAxis
                  tick={{ fill: '#4a6075', fontSize: 9, fontFamily: 'IBM Plex Mono' }}
                  axisLine={false} tickLine={false} />
                <Tooltip content={<CustomTooltip />} />
                <Line type="monotone" dataKey="total" name="Total"
                  stroke="#38bdf8" strokeWidth={2} dot={false} />
                <Line type="monotone" dataKey="auto" name="Auto"
                  stroke="#34d399" strokeWidth={1.5} dot={false} strokeDasharray="4 2" />
                <Line type="monotone" dataKey="review" name="Review"
                  stroke="#f59e0b" strokeWidth={1.5} dot={false} strokeDasharray="4 2" />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}

      {/* Urgency distribution */}
      {urgencyData.length > 0 && (
        <div className="rounded-xl border border-b1 bg-s1/80 overflow-hidden">
          <div className="px-4 py-3 border-b border-b1">
            <p className="font-mono text-[9px] tracking-widest text-muted">URGENCY DISTRIBUTION</p>
          </div>
          <div className="p-4">
            <ResponsiveContainer width="100%" height={100}>
              <BarChart data={urgencyData} barSize={28}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e2530" vertical={false} />
                <XAxis dataKey="name"
                  tick={{ fill: '#4a6075', fontSize: 9, fontFamily: 'IBM Plex Mono' }}
                  axisLine={false} tickLine={false} />
                <YAxis
                  tick={{ fill: '#4a6075', fontSize: 9, fontFamily: 'IBM Plex Mono' }}
                  axisLine={false} tickLine={false} />
                <Tooltip content={<CustomTooltip />} />
                <Bar dataKey="total" name="Items" fill="#a78bfa" opacity={0.8} radius={[3,3,0,0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      )}
    </div>
  )
}
