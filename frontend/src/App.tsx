import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import Layout from "./components/Layout";
import { Spinner } from "./components/common";
import Welcome from "./pages/Welcome";
import { Forgot, Login, Register } from "./pages/Auth";
import Dashboard from "./pages/Dashboard";
import { FarmEditor, FarmList } from "./pages/Farms";
import FarmDetail from "./pages/FarmDetail";
import Alerts from "./pages/Alerts";
import Settings from "./pages/Settings";
import Intelligence from "./pages/Intelligence";
import AgentMonitor from "./pages/AgentMonitor";
import WhatIfPage from "./pages/WhatIfPage";
import Legal from "./pages/Legal";
import Maps from "./pages/Maps";
import AssistantPage from "./pages/AssistantPage";
import HealthPage from "./pages/HealthPage";
import SoilPage from "./pages/SoilPage";
import SoilColorPage from "./pages/SoilColorPage";
import CloudPage from "./pages/CloudPage";
import WeatherPage from "./pages/WeatherPage";
import YieldPage from "./pages/YieldPage";
import ReportsPage from "./pages/ReportsPage";
import Field3D from "./pages/Field3D";
import Advisor from "./pages/Advisor";

function Protected() {
  const { user, ready } = useAuth();
  if (!ready) return <Spinner />;
  return user ? <Layout /> : <Navigate to="/login" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Welcome />} />
      <Route path="/privacy" element={<Legal kind="privacy" />} />
      <Route path="/terms" element={<Legal kind="terms" />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/forgot" element={<Forgot />} />
      <Route path="/app" element={<Protected />}>
        <Route index element={<Dashboard />} />
        <Route path="farms" element={<FarmList />} />
        <Route path="farms/new" element={<FarmEditor />} />
        <Route path="farms/:id" element={<FarmDetail />} />
        <Route path="farms/:id/edit" element={<FarmEditor />} />
        <Route path="farms/:id/3d" element={<Field3D />} />
        <Route path="maps" element={<Maps />} />
        <Route path="health" element={<HealthPage />} />
        <Route path="soil" element={<SoilPage />} />
        <Route path="soil-color" element={<SoilColorPage />} />
        <Route path="cloud" element={<CloudPage />} />
        <Route path="weather" element={<WeatherPage />} />
        <Route path="yield" element={<YieldPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="advisor" element={<Advisor />} />
        <Route path="intelligence" element={<Intelligence />} />
        <Route path="agents" element={<AgentMonitor />} />
        <Route path="whatif" element={<WhatIfPage />} />
        <Route path="settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
