import React from 'react'

const DB_TYPES = {
  mysql: { label: 'MySQL', color: '#00758f' },
  postgresql: { label: 'PostgreSQL', color: '#336791' },
  sqlserver: { label: 'SQL Server', color: '#cc2927' },
  oracle: { label: 'Oracle', color: '#f80000' },
  sqlite: { label: 'SQLite', color: '#003b57' },
}

export default function DbTypeTag({ type, showLabel = true }) {
  if (!type) return null
  
  const dbInfo = DB_TYPES[type] || { label: type, color: '#666' }
  
  return (
    <span
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: '6px',
      }}
    >
      <span
        style={{
          display: 'inline-block',
          width: '20px',
          height: '20px',
          lineHeight: '20px',
          textAlign: 'center',
          borderRadius: '4px',
          fontSize: '10px',
          fontWeight: 'bold',
          color: '#fff',
          background: dbInfo.color,
        }}
      >
        {type.substring(0, 2).toUpperCase()}
      </span>
      {showLabel && (
        <span style={{ color: dbInfo.color, fontWeight: 500 }}>
          {dbInfo.label}
        </span>
      )}
    </span>
  )
}

export { DB_TYPES }