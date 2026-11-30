import React from 'react'
import { Layout as AntLayout } from 'antd'
import { Routes, Route, Link, useLocation } from 'react-router-dom'
import { DatabaseOutlined, SyncOutlined, HistoryOutlined, DeleteOutlined, FileSearchOutlined } from '@ant-design/icons'

import ConnectionsPage from './pages/ConnectionsPage'
import SyncPage from './pages/SyncPage'
import DeletePage from './pages/DeletePage'
import HistoryPage from './pages/HistoryPage'
import QueryPage from './pages/QueryPage'

const { Header, Content, Sider } = AntLayout

const menuItems = [
  { key: '/connections', icon: <DatabaseOutlined />, label: '数据源配置' },
  { key: '/query', icon: <FileSearchOutlined />, label: '数据查询' },
  { key: '/sync', icon: <SyncOutlined />, label: '同步任务' },
  { key: '/delete', icon: <DeleteOutlined />, label: '数据删除' },
  { key: '/history', icon: <HistoryOutlined />, label: '历史记录' },
]

function App() {
  const location = useLocation()
  
  return (
    <AntLayout style={{ minHeight: '100vh' }}>
      <Header style={{ 
        background: '#001529', 
        padding: '0 24px', 
        display: 'flex', 
        alignItems: 'center' 
      }}>
        <div style={{ 
          color: '#fff', 
          fontSize: '18px', 
          fontWeight: 'bold',
          marginRight: 'auto'
        }}>
          数渡 · 数据同步工具
        </div>
      </Header>
      
      <AntLayout>
        <Sider width={200} style={{ background: '#fff' }}>
          <nav style={{ paddingTop: '16px' }}>
            {menuItems.map(item => (
              <Link
                key={item.key}
                to={item.key}
                style={{
                  display: 'block',
                  padding: '12px 24px',
                  color: location.pathname.startsWith(item.key) ? '#1677ff' : '#333',
                  background: location.pathname.startsWith(item.key) ? '#e6f4ff' : 'transparent',
                  borderRight: location.pathname.startsWith(item.key) ? '3px solid #1677ff' : 'none',
                  textDecoration: 'none',
                  transition: 'all 0.2s',
                }}
              >
                {item.icon} <span style={{ marginLeft: '8px' }}>{item.label}</span>
              </Link>
            ))}
          </nav>
        </Sider>
        
        <Content>
          <div style={{ padding: '24px', background: '#fff', minHeight: 'calc(100vh - 64px)' }}>
            <Routes>
              <Route path="/" element={<SyncPage />} />
              <Route path="/connections" element={<ConnectionsPage />} />
              <Route path="/sync" element={<SyncPage />} />
              <Route path="/delete" element={<DeletePage />} />
              <Route path="/query" element={<QueryPage />} />
              <Route path="/history" element={<HistoryPage />} />
            </Routes>
          </div>
        </Content>
      </AntLayout>
    </AntLayout>
  )
}

export default App