import {
  AlertTriangle, Bot, Brain, BookOpen, Calculator, Check, CheckCircle2, ChevronDown, Cloud, Code2, Copy,
  Database, Eraser, ExternalLink, FileText, Folder, Globe, Image as ImageIcon, Info, Lightbulb, Link2,
  Loader2, Mail, Music2, Package, PanelRight, Play, RotateCcw, Search, Send, Server, Settings2, ShieldAlert, Sparkles,
  Square, Table2, Terminal, User, Video, Wifi, WifiOff, Wrench, X,
  type LucideIcon,
} from "lucide-react";

/** Name -> icon. Config/JSON refers to icons by these names. Add more here. */
export const icons: Record<string, LucideIcon> = {
  AlertTriangle, Bot, Brain, BookOpen, Calculator, Check, CheckCircle2, ChevronDown, Cloud, Code2, Copy,
  Database, Eraser, ExternalLink, FileText, Folder, Globe, ImageIcon, Info, Lightbulb, Link2, Loader2,
  Mail, Music2, Package, PanelRight, Play, RotateCcw, Search, Send, Server, Settings2, ShieldAlert, Sparkles, Square,
  Table2, Terminal, User, Video, Wifi, WifiOff, Wrench, X,
};

export function getIcon(name: string | undefined, fallback = "Sparkles"): LucideIcon {
  return (name && icons[name]) || icons[fallback] || Sparkles;
}
