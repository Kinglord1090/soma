import { createContext, useContext, useEffect, useState } from "react";
import { api, getToken, setToken, SESSION_ENDED } from "./api/client.js";
const AuthContext = createContext(null);
export function AuthProvider({
  children
}) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    if (!getToken()) {
      setLoading(false);
      return;
    }
    api.auth.me().then(u => setUser(u)).catch(() => setToken(null)).finally(() => setLoading(false));
  }, []);
  useEffect(() => {
    const end = () => setUser(null);
    window.addEventListener(SESSION_ENDED, end);
    return () => window.removeEventListener(SESSION_ENDED, end);
  }, []);
  const login = async (username, password) => {
    const res = await api.auth.login(username, password);
    setToken(res.access_token);
    setUser({
      id: res.user_id,
      username: res.username,
      is_admin: res.is_admin
    });
  };
  const register = async (username, password) => {
    const res = await api.auth.register(username, password);
    setToken(res.access_token);
    setUser({
      id: res.user_id,
      username: res.username,
      is_admin: res.is_admin
    });
  };
  const logout = () => {
    setToken(null);
    setUser(null);
  };
  return <AuthContext.Provider value={{
    user,
    loading,
    login,
    register,
    logout
  }}>{children}</AuthContext.Provider>;
}
export function useAuth() {
  return useContext(AuthContext);
}
