import React from 'react'

const ENV_COLORS = {
  dev: 'blue',
  test: 'orange',
  staging: 'purple',
  prod: 'red',
}

const ENV_LABELS = {
  dev: '开发',
  test: '测试',
  staging: '预发布',
  prod: '生产',
}

export default function EnvTag({ env }) {
  if (!env) return null
  
  return (
    <span 
      className={`env-tag ${env}`}
      style={{
        background: ENV_COLORS[env] === 'blue' ? '#e6f4ff' :
                    ENV_COLORS[env] === 'orange' ? '#fff7e6' :
                    ENV_COLORS[env] === 'purple' ? '#f9f0ff' :
                    '#fff1f0',
        color: ENV_COLORS[env] === 'blue' ? '#1677ff' :
               ENV_COLORS[env] === 'orange' ? '#fa8c16' :
               ENV_COLORS[env] === 'purple' ? '#722ed1' :
               '#ff4d4f',
        border: `1px solid ${
          ENV_COLORS[env] === 'blue' ? '#91caff' :
          ENV_COLORS[env] === 'orange' ? '#ffd591' :
          ENV_COLORS[env] === 'purple' ? '#d3adf7' :
          '#ffa39e'
        }`,
      }}
    >
      {env}
    </span>
  )
}

export { ENV_COLORS, ENV_LABELS }