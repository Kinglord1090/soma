import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App.jsx";
import { ActivityProvider } from "./ActivityContext.jsx";
import { AuthProvider } from "./AuthContext.jsx";
import { ThemeProvider } from "./ThemeContext.jsx";
import ErrorBoundary from "./components/ErrorBoundary.jsx";
import { ToastProvider } from "./components/Toasts.jsx";
import "./index.css";
ReactDOM.createRoot(document.getElementById("root")).render(<React.StrictMode>
    <ErrorBoundary>
      <ThemeProvider>
        <BrowserRouter future={{
        v7_startTransition: true,
        v7_relativeSplatPath: true
      }}>
          <AuthProvider>
            <ToastProvider>
              <ActivityProvider>
                <App />
              </ActivityProvider>
            </ToastProvider>
          </AuthProvider>
        </BrowserRouter>
      </ThemeProvider>
    </ErrorBoundary>
  </React.StrictMode>);
