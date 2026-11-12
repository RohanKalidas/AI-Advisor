"use client";

import React, { useState, useRef, useEffect } from 'react';
import { Send, FileText, AlertCircle, GraduationCap } from 'lucide-react';

const BACKEND_URL = "http://127.0.0.1:8000";

type Message = { role: "user" | "assistant"; text: string; status?: string; citations?: any[] };
type TakenCourse = { course_id: string; status: string; grade?: string; credits?: number; term?: number };
type StudentProfile = { courses: TakenCourse[]; programs: string[]; catalog_year?: number; target_graduation_term?: number; interests: string[]; unreadable: string[] };

export default function AIAdvisor() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [auditText, setAuditText] = useState("");
  const [profile, setProfile] = useState<StudentProfile | null>(null);
  
  const [isLoading, setIsLoading] = useState(false);
  const [isParsing, setIsParsing] = useState(false);
  
  const [targetTerm, setTargetTerm] = useState(202808); // Default Fall 2028
  const [interests, setInterests] = useState("");

  const chatEndRef = useRef<HTMLDivElement>(null);

  // Auto-scroll to bottom of chat
  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const handleParseAudit = async () => {
    if (!auditText.trim()) return;
    setIsParsing(true);
    try {
      const res = await fetch(`${BACKEND_URL}/audit/parse`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ audit_text: auditText })
      });
      if (res.ok) {
        const data = await res.json();
        // Initialize interests and graduation term if empty
        data.interests = interests ? interests.split(",").map(i => i.trim()) : [];
        data.target_graduation_term = targetTerm;
        setProfile(data);
      }
    } catch (err) {
      console.error("Failed to parse audit", err);
    } finally {
      setIsParsing(false);
    }
  };

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || isLoading) return;

    const userText = input.trim();
    const newMsg: Message = { role: "user", text: userText };
    setMessages(prev => [...prev, newMsg]);
    setInput("");
    setIsLoading(true);

    try {
      // Get last 10 messages, truncate each to 4000 chars per contract
      const history = messages.slice(-10).map(m => ({
        role: m.role,
        text: m.text.substring(0, 4000)
      }));

      // Update profile with latest sidebar goals before sending
      let currentProfile = profile;
      if (currentProfile) {
        currentProfile = {
          ...currentProfile,
          interests: interests ? interests.split(",").map(i => i.trim()) : [],
          target_graduation_term: targetTerm
        };
      }

      const res = await fetch(`${BACKEND_URL}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: userText.substring(0, 2000), // Cap at 2000 per contract
          history,
          profile: currentProfile
        })
      });

      if (res.ok) {
        const data = await res.json();
        setMessages(prev => [...prev, {
          role: "assistant",
          text: data.text,
          status: data.status,
          citations: data.citations
        }]);
      }
    } catch (err) {
      console.error("Failed to send message", err);
      setMessages(prev => [...prev, { role: "assistant", text: "Connection error. Please ensure the backend is running." }]);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex flex-col font-sans">
      {/* HEADER */}
      <header className="bg-white border-b border-slate-200 px-6 py-4 flex items-center shadow-sm z-10 sticky top-0">
        <div className="w-3 h-3 rounded-full bg-umdRed mr-3"></div>
        <h1 className="text-xl font-semibold tracking-tight text-slate-900 flex items-center gap-2">
          UMD AI Advisor
        </h1>
        <span className="ml-4 text-sm text-slate-500 font-medium border-l border-slate-200 pl-4">CS Degree Planning</span>
      </header>

      {/* MAIN CONTENT SPLIT */}
      <main className="flex-1 max-w-7xl w-full mx-auto p-4 md:p-6 grid grid-cols-1 lg:grid-cols-12 gap-8">
        
        {/* LEFT COLUMN: Audit & Profile */}
        <div className="lg:col-span-4 flex flex-col space-y-6 h-full">
          
          {!profile ? (
            /* Upload State */
            <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-100 flex flex-col flex-1">
              <div className="flex items-center gap-2 mb-4 text-slate-900">
                <FileText className="w-5 h-5 text-umdRed" />
                <h2 className="text-lg font-semibold">Upload Degree Audit</h2>
              </div>
              <p className="text-sm text-slate-500 mb-4">Paste your unofficial transcript or degree audit text below.</p>
              <textarea 
                className="flex-1 w-full bg-slate-50 border border-slate-200 rounded-xl p-4 text-sm focus:outline-none focus:ring-2 focus:ring-umdRed/20 focus:border-umdRed transition-all resize-none min-h-[200px]"
                placeholder="Student: Sample Student&#10;Program: CMSC Major&#10;..."
                value={auditText}
                onChange={(e) => setAuditText(e.target.value)}
              />
              <button 
                onClick={handleParseAudit}
                disabled={isParsing || !auditText.trim()}
                className="mt-4 w-full bg-slate-900 hover:bg-slate-800 disabled:bg-slate-300 text-white font-medium py-2.5 rounded-xl transition-colors shadow-sm"
              >
                {isParsing ? "Parsing..." : "Parse Audit"}
              </button>
            </div>
          ) : (
            /* Parsed Profile State */
            <>
              <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-100 flex-1 overflow-hidden flex flex-col">
                <div className="flex items-center justify-between mb-4">
                  <div className="flex items-center gap-2 text-slate-900">
                    <GraduationCap className="w-5 h-5 text-umdRed" />
                    <h2 className="text-lg font-semibold">Your Coursework</h2>
                  </div>
                  <button onClick={() => setProfile(null)} className="text-xs text-slate-400 hover:text-slate-600 underline">Reset</button>
                </div>
                
                <div className="overflow-y-auto flex-1 pr-2">
                  <table className="w-full text-sm text-left">
                    <tbody>
                      {profile.courses.map((c, i) => (
                        <tr key={i} className="border-b border-slate-50 last:border-0">
                          <td className="py-3 font-medium text-slate-900">{c.course_id}</td>
                          <td className={`py-3 font-medium ${c.status === 'completed' ? 'text-emerald-600' : 'text-slate-500'}`}>
                            {c.status === 'in_progress' ? 'In Progress' : c.status === 'transfer' ? 'Transfer' : 'Completed'}
                          </td>
                          <td className="py-3 text-right font-medium text-slate-900">{c.grade || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* Warnings */}
              {profile.unreadable && profile.unreadable.length > 0 && (
                <div className="bg-amber-50 border-l-4 border-amber-400 rounded-r-xl p-4 shadow-sm">
                  <div className="flex items-center gap-2 mb-2 text-amber-800">
                    <AlertCircle className="w-4 h-4" />
                    <h3 className="font-semibold text-sm">Audit Warnings</h3>
                  </div>
                  <ul className="text-amber-700 text-xs list-disc list-inside space-y-1">
                    {profile.unreadable.map((text, i) => (
                      <li key={i} className="truncate" title={text}>{text}</li>
                    ))}
                  </ul>
                </div>
              )}
            </>
          )}

          {/* Profile Goals */}
          <div className="bg-white rounded-2xl p-6 shadow-sm border border-slate-100 space-y-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Target Graduation</label>
              <select 
                value={targetTerm}
                onChange={(e) => setTargetTerm(Number(e.target.value))}
                className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-umdRed/20 focus:border-umdRed transition-all"
              >
                <option value={202601}>Spring 2026</option>
                <option value={202608}>Fall 2026</option>
                <option value={202701}>Spring 2027</option>
                <option value={202708}>Fall 2027</option>
                <option value={202801}>Spring 2028</option>
                <option value={202808}>Fall 2028</option>
              </select>
            </div>
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-1">Interests</label>
              <input 
                type="text" 
                value={interests}
                onChange={(e) => setInterests(e.target.value)}
                placeholder="e.g. machine learning, security" 
                className="w-full bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-umdRed/20 focus:border-umdRed transition-all" 
              />
            </div>
          </div>
        </div>

        {/* RIGHT COLUMN: Chat Interface */}
        <div className="lg:col-span-8 flex flex-col relative h-[calc(100vh-8rem)]">
          
          {/* Chat History Area */}
          <div className="flex-1 overflow-y-auto pb-24 space-y-6 pr-2 lg:pr-4 scroll-smooth">
            {messages.length === 0 ? (
              <div className="h-full flex items-center justify-center text-slate-400 text-sm">
                Ask a question to get started.
              </div>
            ) : (
              messages.map((msg, idx) => (
                <div key={idx} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                  <div className={`
                    rounded-2xl px-5 py-4 max-w-[90%] shadow-sm
                    ${msg.role === 'user' 
                      ? 'bg-slate-900 text-white rounded-tr-sm' 
                      : 'bg-white border border-slate-100 rounded-tl-sm text-slate-700'}
                  `}>
                    <div className="text-sm leading-relaxed whitespace-pre-wrap">
                      {msg.text}
                    </div>
                    
                    {/* Citations / Status */}
                    {msg.role === 'assistant' && (
                      <div className="mt-3 pt-3 border-t border-slate-50 flex flex-wrap gap-2 items-center">
                        {msg.status === 'insufficient_evidence' && (
                          <span className="text-xs font-medium text-amber-600 bg-amber-50 px-2 py-1 rounded-md">Not enough evidence</span>
                        )}
                        {msg.citations?.map((c, i) => (
                          <span key={i} title={c.detail} className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 text-slate-600 cursor-help border border-slate-200">
                            [S{i+1}] {c.source_id}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}
            {isLoading && (
              <div className="flex justify-start">
                <div className="bg-white rounded-2xl rounded-tl-sm px-5 py-4 shadow-sm border border-slate-100 flex items-center gap-2">
                  <div className="w-2 h-2 bg-slate-300 rounded-full animate-bounce"></div>
                  <div className="w-2 h-2 bg-slate-300 rounded-full animate-bounce delay-100"></div>
                  <div className="w-2 h-2 bg-slate-300 rounded-full animate-bounce delay-200"></div>
                </div>
              </div>
            )}
            <div ref={chatEndRef} />
          </div>

          {/* Floating Chat Input Pill */}
          <div className="absolute bottom-0 left-0 right-0 pt-4 bg-gradient-to-t from-slate-50 via-slate-50 to-transparent">
            <form onSubmit={handleSendMessage} className="relative max-w-3xl mx-auto">
              <div className="bg-white rounded-full shadow-lg border border-slate-200 p-2 flex items-center focus-within:ring-2 focus-within:ring-umdRed/20 focus-within:border-umdRed transition-all">
                <input 
                  type="text" 
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  maxLength={2000}
                  placeholder="Ask about a UMD course or requirement..." 
                  className="flex-1 bg-transparent px-4 py-2 text-sm text-slate-900 focus:outline-none placeholder-slate-400"
                />
                <button 
                  type="submit"
                  disabled={!input.trim() || isLoading}
                  className="bg-umdRed hover:bg-[#c6152c] disabled:bg-slate-300 transition-colors text-white rounded-full p-2.5 flex items-center justify-center shadow-sm ml-2"
                >
                  <Send className="w-4 h-4" />
                </button>
              </div>
              <div className="absolute -bottom-5 right-4 text-[10px] text-slate-400 font-medium">
                {input.length} / 2000
              </div>
            </form>
          </div>
          
        </div>
      </main>
    </div>
  );
}
