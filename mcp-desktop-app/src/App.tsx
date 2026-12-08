import { useState, useEffect } from 'react';
import { invoke } from '@tauri-apps/api/core';
import './App.css';

interface ServerConfig {
  id: string;
  name: string;
  url: string;
  token?: string;
  description?: string;
}

interface McpTool {
  name: string;
  description?: string;
  inputSchema: any;
  annotations?: {
    readOnlyHint?: boolean;
    destructiveHint?: boolean;
    openWorldHint?: boolean;
  };
}

interface McpResource {
  uri: string;
  name: string;
  description?: string;
  mimeType?: string;
}

interface PromptArgument {
  name: string;
  description?: string;
  required?: boolean;
}

interface McpPrompt {
  name: string;
  description?: string;
  arguments?: PromptArgument[];
}

interface RpcLogEntry {
  id: string;
  timestamp: string;
  method: string;
  request: any;
  response?: any;
  error?: string;
  duration_ms?: number;
}

type TabType = 'servers' | 'tools' | 'resources' | 'prompts' | 'log';

function App() {
  const [activeTab, setActiveTab] = useState<TabType>('servers');
  const [servers, setServers] = useState<ServerConfig[]>([]);
  const [currentServer, setCurrentServer] = useState<string>('');
  const [tools, setTools] = useState<McpTool[]>([]);
  const [resources, setResources] = useState<McpResource[]>([]);
  const [prompts, setPrompts] = useState<McpPrompt[]>([]);
  const [rpcLog, setRpcLog] = useState<RpcLogEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string>('');

  // Server form state
  const [serverForm, setServerForm] = useState({
    name: '',
    url: '',
    token: '',
    description: '',
  });

  // Tool invocation state
  const [selectedTool, setSelectedTool] = useState<McpTool | null>(null);
  const [toolArgs, setToolArgs] = useState<string>('{}');
  const [toolResult, setToolResult] = useState<any>(null);

  // Resource and prompt state
  const [selectedResource, setSelectedResource] = useState<McpResource | null>(null);
  const [resourceResult, setResourceResult] = useState<any>(null);
  const [selectedPrompt, setSelectedPrompt] = useState<McpPrompt | null>(null);
  const [promptArgs, setPromptArgs] = useState<string>('{}');
  const [promptResult, setPromptResult] = useState<any>(null);

  useEffect(() => {
    loadServers();
    loadRpcLog();
  }, []);

  const loadServers = async () => {
    try {
      const result = await invoke<ServerConfig[]>('list_servers');
      setServers(result);
    } catch (e) {
      console.error('Failed to load servers:', e);
    }
  };

  const loadRpcLog = async () => {
    try {
      const result = await invoke<RpcLogEntry[]>('get_rpc_log');
      setRpcLog(result);
    } catch (e) {
      console.error('Failed to load RPC log:', e);
    }
  };

  const connectServer = async () => {
    if (!serverForm.name || !serverForm.url) {
      setError('Name and URL are required');
      return;
    }

    setLoading(true);
    setError('');

    try {
      const config: ServerConfig = {
        id: `server-${Date.now()}`,
        name: serverForm.name,
        url: serverForm.url,
        token: serverForm.token || undefined,
        description: serverForm.description || undefined,
      };

      await invoke('connect_server', { config });
      await loadServers();
      setServerForm({ name: '', url: '', token: '', description: '' });
      setError('');
    } catch (e: any) {
      setError(`Failed to connect: ${e}`);
    } finally {
      setLoading(false);
    }
  };

  const disconnectServer = async (serverId: string) => {
    try {
      await invoke('disconnect_server', { serverId });
      await loadServers();
      if (currentServer === serverId) {
        setCurrentServer('');
        setTools([]);
        setResources([]);
        setPrompts([]);
        setSelectedTool(null);
        setSelectedResource(null);
        setSelectedPrompt(null);
      }
    } catch (e: any) {
      setError(`Failed to disconnect: ${e}`);
    }
  };

  const selectServer = async (serverId: string) => {
    setCurrentServer(serverId);
    setLoading(true);
    setError('');
    setSelectedTool(null);
    setSelectedResource(null);
    setResourceResult(null);
    setSelectedPrompt(null);
    setPromptResult(null);

    try {
      const toolsResult = await invoke<McpTool[]>('list_tools', { serverId });
      setTools(toolsResult);

      try {
        const resourcesResult = await invoke<McpResource[]>('list_resources', { serverId });
        setResources(resourcesResult);
      } catch {
        // Resources might not be supported
        setResources([]);
      }

      try {
        const promptsResult = await invoke<McpPrompt[]>('list_prompts', { serverId });
        setPrompts(promptsResult);
      } catch {
        // Prompts might not be supported
        setPrompts([]);
      }
    } catch (e: any) {
      setError(`Failed to load server data: ${e}`);
    } finally {
      setLoading(false);
    }
  };

  const invokeTool = async () => {
    if (!selectedTool || !currentServer) return;

    setLoading(true);
    setError('');
    setToolResult(null);

    try {
      const args = JSON.parse(toolArgs);
      const result = await invoke('call_tool', {
        serverId: currentServer,
        toolName: selectedTool.name,
        arguments: args,
      });
      setToolResult(result);
      await loadRpcLog();
    } catch (e: any) {
      setError(`Tool invocation failed: ${e}`);
    } finally {
      setLoading(false);
    }
  };

  const readResource = async (resource: McpResource) => {
    if (!currentServer) return;

    setSelectedResource(resource);
    setResourceResult(null);
    setLoading(true);
    setError('');

    try {
      const result = await invoke('read_resource', {
        serverId: currentServer,
        uri: resource.uri,
      });
      setResourceResult(result);
    } catch (e: any) {
      setError(`Failed to read resource: ${e}`);
    } finally {
      setLoading(false);
    }
  };

  const invokePrompt = async () => {
    if (!selectedPrompt || !currentServer) return;

    setLoading(true);
    setError('');
    setPromptResult(null);

    try {
      const args = JSON.parse(promptArgs);
      const result = await invoke('get_prompt', {
        serverId: currentServer,
        promptName: selectedPrompt.name,
        arguments: args,
      });
      setPromptResult(result);
    } catch (e: any) {
      setError(`Failed to get prompt: ${e}`);
    } finally {
      setLoading(false);
    }
  };

  const clearLog = async () => {
    try {
      await invoke('clear_rpc_log');
      setRpcLog([]);
    } catch (e: any) {
      setError(`Failed to clear log: ${e}`);
    }
  };

  return (
    <div className="app">
      <header className="header">
        <h1>🔌 MCP Desktop</h1>
        <p>Universal Model Context Protocol Client</p>
      </header>

      <nav className="tabs">
        <button
          className={activeTab === 'servers' ? 'active' : ''}
          onClick={() => setActiveTab('servers')}
        >
          Servers
        </button>
        <button
          className={activeTab === 'tools' ? 'active' : ''}
          onClick={() => setActiveTab('tools')}
          disabled={!currentServer}
        >
          Tools ({tools.length})
        </button>
        <button
          className={activeTab === 'resources' ? 'active' : ''}
          onClick={() => setActiveTab('resources')}
          disabled={!currentServer}
        >
          Resources ({resources.length})
        </button>
        <button
          className={activeTab === 'prompts' ? 'active' : ''}
          onClick={() => setActiveTab('prompts')}
          disabled={!currentServer}
        >
          Prompts ({prompts.length})
        </button>
        <button
          className={activeTab === 'log' ? 'active' : ''}
          onClick={() => { setActiveTab('log'); loadRpcLog(); }}
        >
          RPC Log ({rpcLog.length})
        </button>
      </nav>

      {error && <div className="error">{error}</div>}

      <main className="content">
        {activeTab === 'servers' && (
          <div className="tab-content">
            <section className="card">
              <h2>Add Server</h2>
              <div className="form">
                <input
                  type="text"
                  placeholder="Server name (e.g., CLAW)"
                  value={serverForm.name}
                  onChange={(e) => setServerForm({ ...serverForm, name: e.target.value })}
                />
                <input
                  type="text"
                  placeholder="URL (e.g., http://localhost:8787/mcp)"
                  value={serverForm.url}
                  onChange={(e) => setServerForm({ ...serverForm, url: e.target.value })}
                />
                <input
                  type="text"
                  placeholder="Bearer token (optional)"
                  value={serverForm.token}
                  onChange={(e) => setServerForm({ ...serverForm, token: e.target.value })}
                />
                <input
                  type="text"
                  placeholder="Description (optional)"
                  value={serverForm.description}
                  onChange={(e) => setServerForm({ ...serverForm, description: e.target.value })}
                />
                <button onClick={connectServer} disabled={loading}>
                  {loading ? 'Connecting...' : 'Connect'}
                </button>
              </div>
            </section>

            <section className="card">
              <h2>Connected Servers</h2>
              {servers.length === 0 ? (
                <p className="muted">No servers connected</p>
              ) : (
                <div className="server-list">
                  {servers.map((server) => (
                    <div
                      key={server.id}
                      className={`server-item ${currentServer === server.id ? 'active' : ''}`}
                    >
                      <div className="server-info" onClick={() => selectServer(server.id)}>
                        <strong>{server.name}</strong>
                        <p className="muted">{server.url}</p>
                        {server.description && <p className="description">{server.description}</p>}
                      </div>
                      <button onClick={() => disconnectServer(server.id)}>Disconnect</button>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}

        {activeTab === 'tools' && currentServer && (
          <div className="tab-content tools-tab">
            <div className="tools-layout">
              <section className="card tool-list">
                <h2>Tools</h2>
                {tools.map((tool) => (
                  <div
                    key={tool.name}
                    className={`tool-item ${selectedTool?.name === tool.name ? 'active' : ''}`}
                    onClick={() => { setSelectedTool(tool); setToolArgs('{}'); setToolResult(null); }}
                  >
                    <strong>{tool.name}</strong>
                    {tool.description && <p className="muted small">{tool.description}</p>}
                    <div className="badges">
                      {tool.annotations?.readOnlyHint && <span className="badge read-only">Read-only</span>}
                      {tool.annotations?.destructiveHint && <span className="badge destructive">Destructive</span>}
                    </div>
                  </div>
                ))}
              </section>

              {selectedTool && (
                <section className="card tool-invoker">
                  <h2>Invoke: {selectedTool.name}</h2>
                  {selectedTool.description && <p className="muted">{selectedTool.description}</p>}
                  
                  <h3>Arguments (JSON)</h3>
                  <textarea
                    value={toolArgs}
                    onChange={(e) => setToolArgs(e.target.value)}
                    rows={8}
                    placeholder='{"key": "value"}'
                  />
                  
                  <button onClick={invokeTool} disabled={loading}>
                    {loading ? 'Invoking...' : 'Invoke Tool'}
                  </button>

                  {toolResult && (
                    <div className="result">
                      <h3>Result</h3>
                      <pre>{JSON.stringify(toolResult, null, 2)}</pre>
                    </div>
                  )}
                </section>
              )}
            </div>
          </div>
        )}

        {activeTab === 'resources' && currentServer && (
          <div className="tab-content">
            <section className="card">
              <h2>Resources</h2>
              {resources.length === 0 ? (
                <p className="muted">No resources available</p>
              ) : (
                <div className="resource-list">
                  {resources.map((resource) => (
                    <div key={resource.uri} className="resource-item">
                      <strong>{resource.name}</strong>
                      <code className="muted small">{resource.uri}</code>
                      {resource.description && <p>{resource.description}</p>}
                      {resource.mimeType && <span className="badge">{resource.mimeType}</span>}
                      <button onClick={() => readResource(resource)} disabled={loading}>
                        {loading && selectedResource?.uri === resource.uri ? 'Reading...' : 'Read Resource'}
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {resourceResult && selectedResource && (
              <section className="card result">
                <h2>Content: {selectedResource.name}</h2>
                <pre>{JSON.stringify(resourceResult, null, 2)}</pre>
              </section>
            )}
          </div>
        )}

        {activeTab === 'prompts' && currentServer && (
          <div className="tab-content tools-tab">
            <div className="tools-layout">
              <section className="card tool-list">
                <h2>Prompts</h2>
                {prompts.length === 0 ? (
                  <p className="muted">No prompts available</p>
                ) : (
                  prompts.map((prompt) => (
                    <div
                      key={prompt.name}
                      className={`tool-item ${selectedPrompt?.name === prompt.name ? 'active' : ''}`}
                      onClick={() => { setSelectedPrompt(prompt); setPromptArgs('{}'); setPromptResult(null); }}
                    >
                      <strong>{prompt.name}</strong>
                      {prompt.description && <p className="muted small">{prompt.description}</p>}
                      {prompt.arguments?.map((argument) => (
                        <p key={argument.name} className="muted small">
                          {argument.name}{argument.required ? ' (required)' : ''}
                        </p>
                      ))}
                    </div>
                  ))
                )}
              </section>

              {selectedPrompt && (
                <section className="card tool-invoker">
                  <h2>Use: {selectedPrompt.name}</h2>
                  {selectedPrompt.description && <p className="muted">{selectedPrompt.description}</p>}

                  <h3>Arguments (JSON)</h3>
                  <textarea
                    value={promptArgs}
                    onChange={(e) => setPromptArgs(e.target.value)}
                    rows={8}
                    placeholder='{"key": "value"}'
                  />

                  <button onClick={invokePrompt} disabled={loading}>
                    {loading ? 'Loading...' : 'Get Prompt'}
                  </button>

                  {promptResult && (
                    <div className="result">
                      <h3>Prompt Messages</h3>
                      <pre>{JSON.stringify(promptResult, null, 2)}</pre>
                    </div>
                  )}
                </section>
              )}
            </div>
          </div>
        )}

        {activeTab === 'log' && (
          <div className="tab-content">
            <section className="card">
              <div className="log-header">
                <h2>RPC Log</h2>
                <button onClick={clearLog}>Clear Log</button>
              </div>
              {rpcLog.length === 0 ? (
                <p className="muted">No RPC calls yet</p>
              ) : (
                <div className="log-entries">
                  {rpcLog.slice().reverse().map((entry) => (
                    <details key={entry.id} className="log-entry">
                      <summary>
                        <span className="timestamp">{new Date(entry.timestamp).toLocaleTimeString()}</span>
                        <span className="method">{entry.method}</span>
                        {entry.duration_ms && <span className="duration">{entry.duration_ms}ms</span>}
                        {entry.error && <span className="badge destructive">Error</span>}
                      </summary>
                      <div className="log-details">
                        <h4>Request</h4>
                        <pre>{JSON.stringify(entry.request, null, 2)}</pre>
                        {entry.response && (
                          <>
                            <h4>Response</h4>
                            <pre>{JSON.stringify(entry.response, null, 2)}</pre>
                          </>
                        )}
                        {entry.error && (
                          <>
                            <h4>Error</h4>
                            <pre className="error">{entry.error}</pre>
                          </>
                        )}
                      </div>
                    </details>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
