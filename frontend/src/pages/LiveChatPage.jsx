import React, { useEffect, useRef, useState } from "react";
import {
  Search,
  ChevronLeft,
  ChevronRight,
  Sparkles,
  Star,
  MessageSquare,
  Phone,
  PhoneCall,
  RefreshCw,
  Clock,
  Check,
  CheckCheck,
  Send,
  Volume2,
  VolumeX,
  ArrowDown,
  ShoppingBag,
  Trash2,
  Paperclip,
  Image as ImageIcon,
  FileText,
  Video,
  Music,
  X,
  Download,
  ExternalLink,
  User,
  Smile,
  ThumbsUp,
  ThumbsDown,
  LogOut,
  Mic,
  Square,
  Volume,
  Volume1,
  Ban,
  MoreVertical,
  MapPin,
  Reply,
  Package
} from "lucide-react";
import { formatToISTTime, formatToISTDateTime, formatChatDateDivider, getMessageISTDateKey } from "../utils/dateUtils";
import api, { getApiBaseUrl } from "../api";
import { getStoredQuickReplies } from "../utils/quickRepliesStorage";
import ChatInputBox from "../components/ChatInputBox";

function renderFormattedText(text) {
  if (!text) return null;
  // URL matching pattern for auto-linking in chat messages
  const urlRegex = /(https?:\/\/[^\s]+)/g;

  // First split by bold markup *...*
  const boldParts = text.split(/(\*[^*\n]+\*)/g);

  return boldParts.map((part, i) => {
    const isBold = part.startsWith("*") && part.endsWith("*") && part.length > 2;
    const content = isBold ? part.slice(1, -1) : part;

    // Check if content contains URLs
    if (urlRegex.test(content)) {
      const subParts = content.split(/(https?:\/\/[^\s]+)/g);
      const renderedSub = subParts.map((sub, j) => {
        if (/^https?:\/\/[^\s]+$/.test(sub)) {
          return (
            <a
              key={`${i}-${j}`}
              href={sub}
              target="_blank"
              rel="noopener noreferrer"
              className="text-blue-600 dark:text-blue-400 underline hover:text-blue-800 break-all font-medium inline-block"
              onClick={(e) => e.stopPropagation()}
            >
              {sub}
            </a>
          );
        }
        return sub;
      });

      return isBold ? (
        <strong key={i} className="font-semibold">{renderedSub}</strong>
      ) : (
        <React.Fragment key={i}>{renderedSub}</React.Fragment>
      );
    }

    if (isBold) {
      return <strong key={i} className="font-semibold">{content}</strong>;
    }
    return part;
  });
}

export default function LiveChatPage({
  chatConversations = [],
  chatMessages = [],
  selectedChatPhone,
  chatLoading,
  chatSending,
  chatReplyText,
  setChatReplyText,
  chatFilterUnreadOnly,
  setChatFilterUnreadOnly,
  chatListCollapsed,
  setChatListCollapsed,
  chatSoundEnabled,
  setChatSoundEnabled,
  playIncomingMessageSound,
  searchTerm,
  onSearchConversations,
  setSearchTerm,
  contacts = [],
  handleSelectConversation,
  fetchChatMessages,
  handleSendChatMessage,
  handleSendChatMedia,
  handleReactToMessage,
  handleDeleteConversation,
  handleBlockContact,
  optOuts = [],
  isNativeApp = false,
  onLogout,
  onLoadMoreConversations,
  hasMoreConversations = false,
  loadingMoreConversations = false
}) {
  const messagesEndRef = useRef(null);
  const messagesContainerRef = useRef(null);
  const isNearBottomRef = useRef(true);
  const prevPhoneRef = useRef(selectedChatPhone);
  const prevMessagesLengthRef = useRef(chatMessages.length);
  const [showScrollBottomBtn, setShowScrollBottomBtn] = useState(false);
  const [showAttachMenu, setShowAttachMenu] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [selectedFileType, setSelectedFileType] = useState("document");
  const [mediaCaption, setMediaCaption] = useState("");
  const [localInputText, setLocalInputText] = useState("");
  const [serverQuickReplies, setServerQuickReplies] = useState([]);
  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [callPermStatus, setCallPermStatus] = useState(null); // null | "checking" | "granted" | "no_permission" | "requesting"
  const [callModalOpen, setCallModalOpen] = useState(false);
  const [callStatusMsg, setCallStatusMsg] = useState("");
  const [profileDrawerOpen, setProfileDrawerOpen] = useState(false);
  const [aiToggling, setAiToggling] = useState(false);
  const profileDrawerOpenRef = useRef(false);

  useEffect(() => {
    if (!onSearchConversations || !searchTerm || !searchTerm.trim()) return;
    const timer = setTimeout(() => onSearchConversations(searchTerm), 300);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  useEffect(() => {
    profileDrawerOpenRef.current = profileDrawerOpen;
  }, [profileDrawerOpen]);

  // Close profile drawer on hardware/browser back or when phone chat selection resets
  useEffect(() => {
    const handleBackDismiss = () => {
      if (profileDrawerOpenRef.current) {
        setProfileDrawerOpen(false);
      }
    };
    window.addEventListener("popstate", handleBackDismiss);
    window.addEventListener("livechat:dismiss_profile", handleBackDismiss);
    return () => {
      window.removeEventListener("popstate", handleBackDismiss);
      window.removeEventListener("livechat:dismiss_profile", handleBackDismiss);
    };
  }, []);

  const [isCalling, setIsCalling] = useState(false);
  const [callDuration, setCallDuration] = useState(0);
  const [activeCallId, setActiveCallId] = useState(null);
  const [isSpeakerOn, setIsSpeakerOn] = useState(true);
  const [replyingToMessage, setReplyingToMessage] = useState(null);
  const peerConnectionRef = useRef(null);
  const localAudioStreamRef = useRef(null);
  const remoteAudioRef = useRef(null);
  const callTimerRef = useRef(null);
  const mediaRecorderRef = useRef(null);
  const audioChunksRef = useRef([]);
  const recordingTimerRef = useRef(null);
  const fileInputRef = useRef(null);
  const replyInputRef = useRef(null);

  // Sync external chatReplyText changes (e.g. from parent initial state)
  useEffect(() => {
    if (chatReplyText !== undefined) {
      setLocalInputText(chatReplyText);
    }
  }, [chatReplyText]);

  // Fetch customizable quick replies (instant local cache + background server sync)
  useEffect(() => {
    const local = getStoredQuickReplies();
    if (local && local.length > 0) {
      setServerQuickReplies(local);
    }
    const fetchQR = async () => {
      try {
        const token = localStorage.getItem("token");
        const res = await api.get("/api/quick-replies");
        if (Array.isArray(res.data) && res.data.length > 0) {
          setServerQuickReplies(res.data);
        }
      } catch (e) { }
    };
    fetchQR();
  }, []);

  const handlePaste = (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (item.type.indexOf("image") !== -1) {
        const file = item.getAsFile();
        if (file) {
          e.preventDefault();
          const ext = file.type.split("/")[1] || "png";
          const imageFile = new File([file], `pasted_image_${Date.now()}.${ext}`, { type: file.type });
          setSelectedFile(imageFile);
          setSelectedFileType("image");
          setShowAttachMenu(false);
          break;
        }
      }
    }
  };

  const startVoiceRecording = async () => {
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        alert("Microphone is not supported in this browser or environment.");
        return;
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunksRef.current = [];

      let mimeType = "audio/webm";
      if (MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {
        mimeType = "audio/webm;codecs=opus";
      } else if (MediaRecorder.isTypeSupported("audio/ogg;codecs=opus")) {
        mimeType = "audio/ogg;codecs=opus";
      } else if (MediaRecorder.isTypeSupported("audio/mp4")) {
        mimeType = "audio/mp4";
      }

      const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
      mediaRecorderRef.current = recorder;

      recorder.ondataavailable = (event) => {
        if (event.data && event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        if (audioChunksRef.current.length > 0 && recorder.__sendOnStop) {
          const actualMime = recorder.mimeType || mimeType || "audio/webm";
          const ext = actualMime.includes("ogg") ? "ogg" : actualMime.includes("mp4") ? "m4a" : "webm";
          const audioBlob = new Blob(audioChunksRef.current, { type: actualMime });
          const audioFile = new File([audioBlob], `voice_note_${Date.now()}.${ext}`, { type: actualMime });
          if (handleSendChatMedia) {
            await handleSendChatMedia({
              file: audioFile,
              mediaType: "audio",
              caption: ""
            });
            setTimeout(() => scrollToBottom("smooth"), 100);
          }
        }
        audioChunksRef.current = [];
        setIsRecording(false);
        setRecordingSeconds(0);
      };

      recorder.__sendOnStop = true;
      recorder.start(250);
      setIsRecording(true);
      setRecordingSeconds(0);

      if (recordingTimerRef.current) clearInterval(recordingTimerRef.current);
      recordingTimerRef.current = setInterval(() => {
        setRecordingSeconds((prev) => prev + 1);
      }, 1000);
    } catch (err) {
      console.error("Failed to start voice recording:", err);
      alert("Microphone access was denied or is unavailable: " + (err.message || err));
    }
  };

  const stopVoiceRecording = (send = true) => {
    if (recordingTimerRef.current) {
      clearInterval(recordingTimerRef.current);
      recordingTimerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.__sendOnStop = send;
      mediaRecorderRef.current.stop();
    } else {
      setIsRecording(false);
      setRecordingSeconds(0);
    }
  };

  useEffect(() => {
    return () => {
      if (recordingTimerRef.current) clearInterval(recordingTimerRef.current);
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        mediaRecorderRef.current.__sendOnStop = false;
        mediaRecorderRef.current.stop();
      }
    };
  }, []);

  // Check WhatsApp call permission when customer is selected
  useEffect(() => {
    if (!selectedChatPhone) {
      setCallPermStatus(null);
      return;
    }
    let isMounted = true;
    const checkPerm = async () => {
      try {
        const res = await api.get(`/api/calls/permission?phone=${encodeURIComponent(selectedChatPhone)}`);
        if (isMounted) {
          const perm = res.data.permission_status;
          if (perm === "temporary" || perm === "permanent" || perm === "granted" || res.data.can_start_call) {
            setCallPermStatus("granted");
          } else {
            setCallPermStatus(perm || "no_permission");
          }
        }
      } catch (err) {
        if (isMounted) setCallPermStatus("no_permission");
      }
    };
    checkPerm();
    return () => { isMounted = false; };
  }, [selectedChatPhone]);

  const handleSendCallPermissionRequest = async () => {
    if (!selectedChatPhone) return;
    try {
      setCallStatusMsg("Sending call request to customer on WhatsApp...");
      await api.post("/api/calls/request-permission", {
        customer_phone: selectedChatPhone,
        custom_message: "We would like to connect with you via WhatsApp Voice Call regarding your inquiry. Please tap Allow below."
      });
      setCallStatusMsg("Request sent! Once customer taps 'Allow' on WhatsApp, you can place the call.");
      setCallPermStatus("pending");
      if (fetchChatMessages) fetchChatMessages(selectedChatPhone, false);
    } catch (err) {
      const msg = err.response?.data?.detail || "Failed to send call request";
      setCallStatusMsg(`Error: ${msg}`);
    }
  };

  const handleStartWhatsAppCall = async () => {
    if (!selectedChatPhone) return;
    try {
      setIsCalling(true);
      setCallStatusMsg("Requesting microphone access...");
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      localAudioStreamRef.current = stream;

      setCallStatusMsg("Initializing WebRTC audio session...");
      const pc = new RTCPeerConnection({
        iceServers: [
          { urls: "stun:stun.l.google.com:19302" },
          { urls: "stun:stun1.l.google.com:19302" }
        ]
      });
      peerConnectionRef.current = pc;

      // Add local audio tracks
      stream.getTracks().forEach((track) => {
        pc.addTrack(track, stream);
      });

      // Handle remote incoming audio from customer
      pc.ontrack = (event) => {
        if (remoteAudioRef.current && event.streams[0]) {
          remoteAudioRef.current.srcObject = event.streams[0];
          remoteAudioRef.current.play().catch(() => { });
        }
      };

      // Detect when peer connection disconnects or closes
      pc.onconnectionstatechange = () => {
        if (pc.connectionState === "disconnected" || pc.connectionState === "closed" || pc.connectionState === "failed") {
          setCallStatusMsg("Call ended by customer.");
          handleEndCall();
        }
      };

      // Create WebRTC Offer
      const offer = await pc.createOffer({
        offerToReceiveAudio: true
      });
      await pc.setLocalDescription(offer);

      setCallStatusMsg("Dialing customer on WhatsApp (+91 88660 22206)...");
      const res = await api.post("/api/calls/initiate", {
        customer_phone: selectedChatPhone,
        sdp_offer: offer.sdp
      });

      const cid = res.data?.call_id || res.data?.meta_response?.calls?.[0]?.id || res.data?.meta_response?.call_id;
      if (cid) {
        setActiveCallId(cid);
        setCallStatusMsg("Ringing on customer's WhatsApp...");
        setCallDuration(0);
        if (callTimerRef.current) clearInterval(callTimerRef.current);
        callTimerRef.current = setInterval(() => {
          setCallDuration((prev) => prev + 1);
        }, 1000);

        // Poll for WebRTC SDP answer from Meta and monitor termination
        let pollCount = 0;
        const answerPoll = setInterval(async () => {
          pollCount += 1;
          // Keep polling for up to 2 hours (7200s) while active
          if (pollCount > 7200 || !peerConnectionRef.current) {
            clearInterval(answerPoll);
            return;
          }
          try {
            const sRes = await api.get(`/api/calls/status?call_id=${encodeURIComponent(cid)}`);
            const ev = sRes.data?.event;
            if (ev?.sdp && peerConnectionRef.current && peerConnectionRef.current.signalingState === "have-local-offer") {
              await peerConnectionRef.current.setRemoteDescription(new RTCSessionDescription({
                type: ev.sdp_type || "answer",
                sdp: ev.sdp
              }));
              setCallStatusMsg("Connected! Live WhatsApp call active.");
            } else if (ev?.event === "terminate" || ev?.event === "reject") {
              setCallStatusMsg("Call ended.");
              clearInterval(answerPoll);
              setTimeout(() => handleEndCall(), 1200);
            }
          } catch (pe) { }
        }, 1000);
      } else {
        setCallStatusMsg("Calling initiated. Waiting for response...");
      }
    } catch (err) {
      console.error("Call error:", err);
      const msg = err.response?.data?.detail || err.message || "Failed to connect call";
      setCallStatusMsg(`Call failed: ${msg}`);
      handleEndCall();
    }
  };

  const handleEndCall = async () => {
    if (callTimerRef.current) {
      clearInterval(callTimerRef.current);
      callTimerRef.current = null;
    }
    if (localAudioStreamRef.current) {
      localAudioStreamRef.current.getTracks().forEach((t) => t.stop());
      localAudioStreamRef.current = null;
    }
    if (peerConnectionRef.current) {
      peerConnectionRef.current.close();
      peerConnectionRef.current = null;
    }
    if (activeCallId) {
      try {
        await api.post("/api/calls/terminate", { call_id: activeCallId });
      } catch (e) { }
      setActiveCallId(null);
    }
    // Reset speakerphone on call end
    try {
      if (window.Capacitor?.Plugins?.LiveChatSync?.setSpeakerphoneOn) {
        window.Capacitor.Plugins.LiveChatSync.setSpeakerphoneOn({ enabled: true });
      }
    } catch (e) { }
    setIsSpeakerOn(true);
    setIsCalling(false);
    setCallDuration(0);
  };

  const toggleSpeakerphone = async () => {
    const nextState = !isSpeakerOn;
    setIsSpeakerOn(nextState);

    // 1. Android Native AudioManager route via LiveChatSync plugin
    try {
      if (window.Capacitor?.Plugins?.LiveChatSync?.setSpeakerphoneOn) {
        await window.Capacitor.Plugins.LiveChatSync.setSpeakerphoneOn({ enabled: nextState });
      }
    } catch (e) {
      console.warn("Native speaker toggle error:", e);
    }

    // 2. Adjust volume on HTML audio element (low/earpiece simulation for browser/web)
    if (remoteAudioRef.current) {
      remoteAudioRef.current.volume = nextState ? 1.0 : 0.25;
    }
  };

  const handleToggleCustomerAi = async (phone, currentDisabled) => {
    if (!phone || aiToggling) return;
    setAiToggling(true);
    try {
      const nextDisabled = !currentDisabled;
      // Optimistically update conversation summary
      const conv = chatConversations.find((c) => c.customer_phone === phone);
      if (conv) conv.ai_disabled = nextDisabled;

      await api.post("/api/chat/toggle-ai", {
        phone: phone,
        ai_disabled: nextDisabled
      });
    } catch (err) {
      console.error("Failed to toggle AI for customer:", err);
      // Revert optimistic update
      const conv = chatConversations.find((c) => c.customer_phone === phone);
      if (conv) conv.ai_disabled = currentDisabled;
    } finally {
      setAiToggling(false);
    }
  };

  const handleFilePicked = (e, forcedType = null) => {
    const file = e.target.files?.[0];
    if (!file) return;

    let type = forcedType;
    if (!type) {
      if (file.type.startsWith("image/")) type = "image";
      else if (file.type.startsWith("video/")) type = "video";
      else if (file.type.startsWith("audio/")) type = "audio";
      else type = "document";
    }

    setSelectedFile(file);
    setSelectedFileType(type);
    setShowAttachMenu(false);
    // Reset file input value so re-selecting same file triggers onChange
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const handleSendMediaSubmit = async (e) => {
    e?.preventDefault();
    if (!selectedFile || !handleSendChatMedia || chatSending) return;

    const fileToSend = selectedFile;
    const typeToSend = selectedFileType;
    const captionToSend = mediaCaption.trim();

    setSelectedFile(null);
    setMediaCaption("");
    setShowAttachMenu(false);

    await handleSendChatMedia({
      file: fileToSend,
      mediaType: typeToSend,
      caption: captionToSend
    });
    setTimeout(() => scrollToBottom("smooth"), 100);
  };

  const scrollToBottom = (behavior = "auto") => {
    if (messagesEndRef.current) {
      messagesEndRef.current.scrollIntoView({ behavior, block: "end" });
    }
    isNearBottomRef.current = true;
    setShowScrollBottomBtn(false);
  };

  const handleScroll = () => {
    const el = messagesContainerRef.current;
    if (!el) return;
    // Distance from bottom in pixels
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    // Consider within 80px as "at bottom"
    const isBottom = distanceFromBottom <= 80;
    isNearBottomRef.current = isBottom;
    setShowScrollBottomBtn(!isBottom && el.scrollHeight > el.clientHeight);
  };

  useEffect(() => {
    const isNewChat = prevPhoneRef.current !== selectedChatPhone;
    prevPhoneRef.current = selectedChatPhone;

    if (isNewChat) {
      // Close profile drawer on conversation switch/re-opening
      setProfileDrawerOpen(false);
      // 1. Switched / opened conversation -> Always scroll to bottom immediately
      isNearBottomRef.current = true;
      setShowScrollBottomBtn(false);
      prevMessagesLengthRef.current = chatMessages.length;
      if (replyInputRef.current) {
        replyInputRef.current.style.height = "auto";
      }
      scrollToBottom("auto");
      return;
    }

    // 2. Same chat, background polling or new messages arrived
    const hasNewMessage = chatMessages.length > prevMessagesLengthRef.current;
    prevMessagesLengthRef.current = chatMessages.length;

    // Only auto-scroll down if user was already at the bottom
    if (isNearBottomRef.current) {
      scrollToBottom(hasNewMessage ? "smooth" : "auto");
    }
  }, [selectedChatPhone, chatMessages]);

  return (
    <div className={`bg-white overflow-hidden flex flex-col flex-1 min-h-0 w-full ${isNativeApp ? "h-[100dvh] rounded-none border-0" : "rounded-2xl border border-gray-200 shadow-sm"}`}>
      {/* Dedicated Native WhatsApp App Top Header (Shown on conversation list) */}
      {isNativeApp && !selectedChatPhone && (
        <div className="bg-[#075E54] text-white px-4 pt-[env(safe-area-inset-top,10px)] pb-2.5 flex items-center justify-between shadow-sm shrink-0 z-30">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-full bg-[#25D366] text-black font-extrabold flex items-center justify-center text-sm shadow-inner shrink-0">
              JW
            </div>
            <div className="min-w-0">
              <h1 className="font-bold text-base tracking-wide leading-tight truncate">JWL Whatsapp</h1>
              <p className="text-[11px] text-emerald-200 flex items-center gap-1.5 leading-tight">
                <span className="w-2 h-2 rounded-full bg-[#25D366] inline-block animate-pulse"></span>
                Live Customer Chat
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => {
                const next = !chatSoundEnabled;
                setChatSoundEnabled(next);
                if (next && playIncomingMessageSound) playIncomingMessageSound(true);
              }}
              className="p-2 rounded-full hover:bg-white/10 text-emerald-100 transition"
              title={chatSoundEnabled ? "Mute sound" : "Enable sound"}
            >
              {chatSoundEnabled ? <Volume2 className="w-4 h-4 text-[#25D366]" /> : <VolumeX className="w-4 h-4 text-emerald-300" />}
            </button>
            {onLogout && (
              <button
                type="button"
                onClick={onLogout}
                className="p-2 rounded-full hover:bg-red-500/20 text-emerald-100 hover:text-white transition"
                title="Exit / Logout"
              >
                <LogOut className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>
      )}
      {/* Top Banner / Live Status Indicator (Desktop only) */}
      {!isNativeApp && <div className="px-6 py-2.5 bg-gradient-to-r from-emerald-50 via-gray-50 to-white border-b border-gray-200 flex items-center justify-between flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <span className="relative flex h-3 w-3">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-3 w-3 bg-[#25D366]"></span>
            </span>
            <span className="text-xs font-bold text-gray-800 uppercase tracking-wider">
              Meta Cloud Webhook Active
            </span>
          </div>
          <span className="text-xs text-gray-400">|</span>
          <span className="text-xs text-gray-600">
            Two-way synchronized live customer conversations
          </span>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() => {
              const next = !chatSoundEnabled;
              setChatSoundEnabled(next);
              if (next && playIncomingMessageSound) {
                playIncomingMessageSound(true);
              }
            }}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold border transition cursor-pointer ${chatSoundEnabled
                ? "bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100"
                : "bg-gray-100 text-gray-500 border-gray-200 hover:bg-gray-200"
              }`}
            title={chatSoundEnabled ? "Sound notifications enabled (Click to mute)" : "Sound notifications muted (Click to unmute)"}
          >
            {chatSoundEnabled ? (
              <>
                <Volume2 className="w-3.5 h-3.5 text-emerald-600" />
                <span>Sound On</span>
              </>
            ) : (
              <>
                <VolumeX className="w-3.5 h-3.5 text-gray-400" />
                <span>Sound Off</span>
              </>
            )}
          </button>
        </div>
      </div>}

      {/* 2-Column WhatsApp Web Layout */}
      <div className="flex-1 flex overflow-hidden min-h-0 relative">
        {/* ── Left Column: Conversation Sidebar (Full-width on mobile when no chat or list active, Collapsible on desktop) ── */}
        <div
          className={`${selectedChatPhone ? "hidden md:flex" : "flex w-full"
            } ${chatListCollapsed ? "md:w-0 md:border-r-0 md:overflow-hidden md:hidden" : "md:w-80 lg:md:w-96 md:border-r md:border-gray-200"
            } flex-col bg-gray-50/60 min-h-0 transition-all duration-300 ease-in-out`}
        >
          {/* Search and Filters */}
          <div className="p-3 border-b border-gray-200 space-y-2 bg-white flex-shrink-0">
            <div className="flex items-center gap-2">
              <div className="relative flex-1">
                <Search className="w-4 h-4 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  placeholder="Search chats..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="w-full pl-9 pr-3 py-2 bg-gray-100/70 border border-gray-200 rounded-lg text-xs focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#25D366]"
                />
              </div>
              <button
                onClick={() => {
                  setChatListCollapsed(true);
                  localStorage.setItem("chatListCollapsed", "true");
                }}
                className="p-2 text-gray-500 hover:text-gray-900 hover:bg-gray-100 rounded-lg transition cursor-pointer"
                title="Collapse conversation list (Full screen chat)"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
            </div>
            <div className="flex items-center justify-between pt-1">
              <button
                onClick={() => setChatFilterUnreadOnly(!chatFilterUnreadOnly)}
                className={`text-xs px-2.5 py-1 rounded-full font-medium transition flex items-center gap-1.5 cursor-pointer ${chatFilterUnreadOnly
                    ? "bg-[#25D366] text-black font-bold shadow-xs"
                    : "bg-gray-100 text-gray-600 hover:bg-gray-200"
                  }`}
              >
                <Sparkles className="w-3 h-3" />
                Unread only ({chatConversations.filter((c) => (c.unread_count || 0) > 0).length})
              </button>
              <span className="text-[11px] text-gray-500">
                {chatConversations.length} conversation{chatConversations.length !== 1 ? "s" : ""}
              </span>
            </div>
          </div>

          {/* Conversation List */}
          <div className="flex-1 overflow-y-auto divide-y divide-gray-100">
            {(() => {
              const digits = searchTerm.replace(/\D/g, "");
              const targetPhone = digits.length === 10 ? `+91${digits}` : digits.length > 10 ? `+${digits}` : "";
              const hasExact = targetPhone && chatConversations.some((c) => c.customer_phone === targetPhone);
              if (!targetPhone || hasExact) return null;
              return (
                <button
                  type="button"
                  onClick={() => handleSelectConversation(targetPhone)}
                  className="w-full p-3.5 text-left bg-emerald-50 hover:bg-emerald-100 transition flex items-center gap-3 border-b border-emerald-100 cursor-pointer"
                >
                  <div className="w-10 h-10 rounded-full bg-[#25D366] text-black font-bold flex items-center justify-center flex-shrink-0 text-sm">
                    +
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-bold text-gray-900 truncate">Start new chat with {targetPhone}</div>
                    <div className="text-[11px] text-emerald-700">Send Direct Send message, PDF, or image</div>
                  </div>
                </button>
              );
            })()}
            {chatConversations
              .filter((conv) => {
                if (chatFilterUnreadOnly && (conv.unread_count || 0) === 0) return false;
                if (!searchTerm.trim()) return true;
                const q = searchTerm.toLowerCase();
                return (
                  (conv.customer_name && conv.customer_name.toLowerCase().includes(q)) ||
                  conv.customer_phone.includes(q) ||
                  (conv.last_message_text && conv.last_message_text.toLowerCase().includes(q))
                );
              })
              .map((conv) => {
                const isSelected = selectedChatPhone === conv.customer_phone;
                const isUnread = (conv.unread_count || 0) > 0;
                const isVip = (conv.total_orders || 0) >= 5;

                return (
                  <div
                    key={conv.customer_phone}
                    onClick={() => handleSelectConversation(conv.customer_phone)}
                    className={`p-3.5 cursor-pointer transition flex items-start gap-3 border-l-4 ${isSelected
                        ? "bg-white border-l-[#25D366] shadow-xs"
                        : isUnread
                          ? "bg-emerald-50/40 border-l-emerald-500 hover:bg-emerald-50/80"
                          : "hover:bg-gray-100/70 border-l-transparent"
                      }`}
                  >
                    {/* Avatar */}
                    <div className="relative flex-shrink-0">
                      <div
                        className={`w-11 h-11 rounded-full flex items-center justify-center font-bold text-sm text-white shadow-xs ${isVip
                            ? "bg-amber-500 ring-2 ring-amber-300"
                            : "bg-emerald-600"
                          }`}
                      >
                        {conv.customer_name ? conv.customer_name.charAt(0).toUpperCase() : "C"}
                      </div>
                      {isVip && (
                        <span
                          title="VIP Customer (5+ orders)"
                          className="absolute -bottom-0.5 -right-0.5 bg-amber-400 text-black rounded-full p-0.5 border border-white shadow-xs"
                        >
                          <Star className="w-2.5 h-2.5 fill-current text-amber-900" />
                        </span>
                      )}
                    </div>

                    {/* Info */}
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between mb-1">
                        <h4 className="text-xs font-bold text-gray-900 truncate">
                          {conv.customer_name || conv.customer_phone}
                        </h4>
                        {conv.last_message_time && (
                          <span className="text-[10px] text-gray-400 whitespace-nowrap ml-1 font-mono">
                            {formatToISTTime(conv.last_message_time)}
                          </span>
                        )}
                      </div>

                      <div className="flex items-center justify-between">
                        <p className="text-xs text-gray-500 truncate flex-1 pr-2">
                          {conv.last_sender === "AGENT" && (
                            <span className="text-emerald-600 font-semibold mr-1">You:</span>
                          )}
                          {conv.last_message_text || "No messages yet"}
                        </p>
                        {isUnread && (
                          <span className="min-w-[18px] h-[18px] px-1.5 flex items-center justify-center bg-[#25D366] text-black text-[10px] font-black rounded-full shadow-xs">
                            {conv.unread_count}
                          </span>
                        )}
                      </div>

                      {/* City & Orders Tag */}
                      <div className="flex items-center justify-between gap-1.5 mt-1.5 text-[10px] text-gray-400">
                        <div className="flex items-center gap-1.5 truncate">
                          <span className="font-mono">{conv.customer_phone}</span>
                          {conv.customer_city && (
                            <>
                              <span>•</span>
                              <span>{conv.customer_city}</span>
                            </>
                          )}
                        </div>
                        {conv.ai_disabled && (
                          <span className="px-1.5 py-0.2 rounded bg-amber-50 text-amber-700 font-semibold border border-amber-200 shrink-0 text-[9px] flex items-center gap-0.5" title="AI auto-replies are paused for this customer">
                            AI OFF
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}

            {/* Load More Button for Pagination */}
            {hasMoreConversations && !searchTerm.trim() && !chatFilterUnreadOnly && (
              <div className="p-3 text-center bg-gray-50/50">
                <button
                  type="button"
                  onClick={onLoadMoreConversations}
                  disabled={loadingMoreConversations}
                  className="w-full py-2 px-3 text-xs font-semibold text-emerald-700 bg-emerald-50 hover:bg-emerald-100 rounded-lg border border-emerald-200 transition cursor-pointer disabled:opacity-50"
                >
                  {loadingMoreConversations ? "Loading next 20..." : "Load Older Conversations (+20)"}
                </button>
              </div>
            )}

            {chatConversations.length === 0 && (
              <div className="p-8 text-center text-gray-400">
                <MessageSquare className="w-8 h-8 mx-auto mb-2 text-gray-300 opacity-60" />
                <p className="text-xs font-semibold">No conversations yet</p>
                <p className="text-[11px] text-gray-400 mt-1">
                  When customers reply to WhatsApp campaigns or message your business, their chats will appear here in real-time.
                </p>
              </div>
            )}
          </div>
        </div>

        {/* ── Right Column: Selected Chat Thread & Reply Box ── */}
        {selectedChatPhone ? (
          <div className="flex-1 flex flex-col bg-[#EFEAE2]/30 min-w-0 overflow-hidden h-full">
            {/* Active Conversation Header */}
            {(() => {
              const activeConv = chatConversations.find(
                (c) => c.customer_phone === selectedChatPhone
              );
              const matchingContact = contacts.find(
                (c) => c.phone === selectedChatPhone
              );
              return (
                <div className={`px-2.5 sm:px-4 py-2 bg-white border-b border-gray-200 flex items-center justify-between gap-2 shadow-xs shrink-0 z-30 ${isNativeApp ? "pt-[max(env(safe-area-inset-top,0px),10px)]" : ""}`}>
                  {/* Left: Back button + Clickable Profile trigger */}
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    {/* Mobile Back to Conversation List button */}
                    <button
                      type="button"
                      onClick={() => handleSelectConversation("")}
                      className="md:hidden p-1.5 -ml-1 text-gray-700 hover:bg-gray-100 rounded-lg transition shrink-0 flex items-center justify-center cursor-pointer"
                      title="Back to conversation list"
                    >
                      <ChevronLeft className="w-5 h-5 text-gray-700" />
                    </button>

                    {/* Desktop expand chat list button */}
                    {chatListCollapsed && (
                      <button
                        type="button"
                        onClick={() => {
                          setChatListCollapsed(false);
                          localStorage.setItem("chatListCollapsed", "false");
                        }}
                        className="hidden md:flex p-1.5 bg-gray-100 hover:bg-gray-200 text-gray-700 rounded-lg transition shrink-0 items-center gap-1 text-xs font-semibold cursor-pointer"
                        title="Show conversation list"
                      >
                        <ChevronRight className="w-4 h-4" />
                        <span className="hidden sm:inline">Chats</span>
                      </button>
                    )}

                    {/* Tappable Profile Area: opens customer profile & options */}
                    <button
                      type="button"
                      onClick={() => setProfileDrawerOpen(true)}
                      className="flex items-center gap-2.5 min-w-0 text-left hover:opacity-85 transition cursor-pointer p-1 -m-1 rounded-lg"
                      title="View Customer Profile & Options"
                    >
                      <div className="w-9 h-9 sm:w-10 sm:h-10 rounded-full bg-[#25D366] text-white flex items-center justify-center font-bold text-xs sm:text-sm shrink-0 shadow-xs">
                        {activeConv?.customer_name
                          ? activeConv.customer_name.charAt(0).toUpperCase()
                          : "C"}
                      </div>
                      <div className="min-w-0">
                        <div className="flex items-center gap-1.5">
                          <h3 className="text-xs sm:text-sm font-bold text-gray-900 truncate max-w-[130px] sm:max-w-[200px]">
                            {activeConv?.customer_name || matchingContact?.name || selectedChatPhone}
                          </h3>
                          {(matchingContact?.total_orders || activeConv?.total_orders || 0) >= 5 && (
                            <span className="px-1.5 py-0.2 bg-amber-100 text-amber-800 font-bold rounded text-[10px] flex items-center gap-0.5 shrink-0">
                              <Star className="w-2.5 h-2.5 fill-amber-500 text-amber-500" /> VIP
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-gray-500 truncate flex items-center gap-1">
                          <span className="font-mono">{selectedChatPhone}</span>
                          {(matchingContact?.city || activeConv?.customer_city) && (
                            <>
                              <span>•</span>
                              <span>{matchingContact?.city || activeConv?.customer_city}</span>
                            </>
                          )}
                        </p>
                      </div>
                    </button>
                  </div>

                  {/* Right Header Toolbar: Clean, compact call & options icons */}
                  <div className="flex items-center gap-1 sm:gap-1.5 shrink-0">
                    {/* Customer AI Reply Toggle Button */}
                    <button
                      type="button"
                      onClick={() => handleToggleCustomerAi(selectedChatPhone, activeConv?.ai_disabled)}
                      disabled={aiToggling}
                      className={`px-2 py-1 sm:px-2.5 sm:py-1.5 rounded-full text-[11px] font-bold transition flex items-center gap-1.5 cursor-pointer border ${
                        activeConv?.ai_disabled
                          ? "bg-amber-50 text-amber-800 border-amber-300 hover:bg-amber-100"
                          : "bg-emerald-50 text-emerald-800 border-emerald-300 hover:bg-emerald-100"
                      }`}
                      title={activeConv?.ai_disabled ? "Click to enable AI replies for this customer" : "Click to disable AI replies for this customer"}
                    >
                      <Sparkles className={`w-3.5 h-3.5 ${activeConv?.ai_disabled ? "text-amber-500" : "text-[#25D366]"}`} />
                      <span className="hidden sm:inline">AI {activeConv?.ai_disabled ? "Paused" : "Active"}</span>
                      <span className={`w-2 h-2 rounded-full ${activeConv?.ai_disabled ? "bg-amber-400" : "bg-[#25D366] animate-pulse"}`} />
                    </button>

                    {/* Quick Call Button */}
                    <a
                      href={`tel:${selectedChatPhone}`}
                      className="p-2 text-emerald-700 hover:bg-emerald-50 rounded-full transition flex items-center justify-center"
                      title={`Call customer (${selectedChatPhone})`}
                    >
                      <Phone className="w-4 h-4" />
                    </a>

                    {/* WhatsApp In-App / WA Call */}
                    <button
                      type="button"
                      onClick={() => {
                        setCallModalOpen(true);
                        setCallStatusMsg("");
                      }}
                      className="p-2 text-emerald-700 hover:bg-emerald-50 rounded-full transition flex items-center justify-center cursor-pointer"
                      title="WhatsApp In-App Call"
                    >
                      <PhoneCall className="w-4 h-4" />
                    </button>

                    {/* Refresh */}
                    <button
                      type="button"
                      onClick={() => fetchChatMessages(selectedChatPhone, false)}
                      disabled={chatLoading}
                      className="p-2 text-gray-500 hover:text-gray-800 hover:bg-gray-100 rounded-full transition cursor-pointer"
                      title="Refresh messages"
                    >
                      <RefreshCw className={`w-4 h-4 ${chatLoading ? "animate-spin" : ""}`} />
                    </button>

                    {/* Profile & Options Menu Trigger */}
                    <button
                      type="button"
                      onClick={() => setProfileDrawerOpen(true)}
                      className="p-2 text-gray-600 hover:text-gray-900 hover:bg-gray-100 rounded-full transition cursor-pointer"
                      title="Customer Details & Actions"
                    >
                      <MoreVertical className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              );
            })()}

            {/* Messages Scroll Area */}
            <div className="flex-1 relative min-h-0 flex flex-col">
              <div
                ref={messagesContainerRef}
                onScroll={handleScroll}
                className="flex-1 p-3 sm:p-5 overflow-y-auto space-y-2.5 bg-[#E5DDD5]/20 min-w-0 overscroll-contain"
              >
                {chatLoading && chatMessages.length === 0 ? (
                  <div className="flex items-center justify-center h-full text-xs text-gray-400 gap-2">
                    <RefreshCw className="w-4 h-4 animate-spin text-emerald-600" />
                    Loading chat history...
                  </div>
                ) : chatMessages.length === 0 ? (
                  <div className="flex flex-col items-center justify-center h-full text-center text-gray-400">
                    <MessageSquare className="w-10 h-10 text-gray-300 mb-2" />
                    <p className="text-xs font-semibold text-gray-600">No messages in this chat yet</p>
                    <p className="text-[11px] text-gray-400 max-w-xs mt-1">
                      Type a friendly reply below to start conversing with this customer on WhatsApp.
                    </p>
                  </div>
                ) : (
                  chatMessages.map((msg, index) => {
                    const isAgent = msg.sender_type === "AGENT";
                    const currentDateKey = getMessageISTDateKey(msg.created_at);
                    const prevDateKey = index > 0 ? getMessageISTDateKey(chatMessages[index - 1]?.created_at) : null;
                    const showDateDivider = index === 0 || (currentDateKey && currentDateKey !== prevDateKey);
                    const dividerText = showDateDivider ? formatChatDateDivider(msg.created_at) : "";

                    return (
                      <React.Fragment key={msg.id || index}>
                        {showDateDivider && dividerText && (
                          <div className="flex justify-center my-3 select-none">
                            <span className="bg-white/80 backdrop-blur-xs text-gray-500 text-[11px] font-semibold px-3 py-1 rounded-full shadow-xs border border-gray-200/60 uppercase tracking-wider">
                              {dividerText}
                            </span>
                          </div>
                        )}
                        <div
                          className={`flex group/msg ${isAgent ? "justify-end" : "justify-start"} mb-1.5`}
                        >
                          <div
                            className={`max-w-[85%] md:max-w-lg break-words rounded-2xl px-4 py-2.5 shadow-xs text-sm relative group ${isAgent
                                ? "bg-[#D9FDD3] text-gray-900 rounded-tr-xs border border-emerald-200/60"
                                : "bg-white text-gray-900 rounded-tl-xs border border-gray-200/80"
                              }`}
                          >
                            {/* Quick Reaction Toolbar & Reply / Tag Button (visible on hover or tap) */}
                            {typeof msg.id === "number" && (
                              <div
                                className={`absolute -top-3.5 ${isAgent ? "left-2" : "right-2"
                                  } opacity-0 group-hover/msg:opacity-100 transition-all duration-150 flex items-center gap-1 bg-white border border-gray-200 shadow-md rounded-full px-2 py-0.5 z-10`}
                              >
                                {handleReactToMessage && (
                                  <>
                                    <button
                                      type="button"
                                      title="Thumbs Up"
                                      onClick={() => handleReactToMessage(msg.id, "👍")}
                                      className={`p-1 rounded-full hover:bg-emerald-50 transition transform hover:scale-125 ${msg.reaction === "👍" ? "text-emerald-600 bg-emerald-100" : "text-gray-500 hover:text-emerald-600"
                                        }`}
                                    >
                                      <ThumbsUp className="w-3.5 h-3.5" />
                                    </button>
                                    <button
                                      type="button"
                                      title="Thumbs Down"
                                      onClick={() => handleReactToMessage(msg.id, "👎")}
                                      className={`p-1 rounded-full hover:bg-rose-50 transition transform hover:scale-125 ${msg.reaction === "👎" ? "text-rose-600 bg-rose-100" : "text-gray-500 hover:text-rose-600"
                                        }`}
                                    >
                                      <ThumbsDown className="w-3.5 h-3.5" />
                                    </button>
                                  </>
                                )}
                                <button
                                  type="button"
                                  title="Reply / Tag this message"
                                  onClick={() => {
                                    setReplyingToMessage(msg);
                                    if (replyInputRef?.current) {
                                      replyInputRef.current.focus();
                                    }
                                  }}
                                  className="p-1 rounded-full text-gray-500 hover:text-emerald-600 hover:bg-emerald-50 transition transform hover:scale-125"
                                >
                                  <Reply className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            )}
                            {isAgent && msg.message_type === "template" && (
                              <div className="text-[10px] font-bold text-amber-800 bg-amber-100/90 px-2 py-0.5 rounded inline-block mb-1">
                                WhatsApp Template Broadcast
                              </div>
                            )}
                            {!isAgent && (
                              <div className="text-[10px] font-bold text-emerald-700 mb-0.5">
                                Customer
                              </div>
                            )}

                            {/* Quoted / Tagged Message Bubble (WhatsApp Swipe-to-Reply) */}
                            {msg.quoted_message && (
                              <div className="mb-2 p-2 rounded-lg bg-black/5 border-l-4 border-emerald-500 text-xs flex gap-2 items-center overflow-hidden">
                                {msg.quoted_message.media_url && (
                                  <img
                                    src={
                                      msg.quoted_message.media_url.startsWith("http")
                                        ? msg.quoted_message.media_url
                                        : `${getApiBaseUrl().replace(/\/$/, "")}${msg.quoted_message.media_url.startsWith("/") ? "" : "/"}${msg.quoted_message.media_url}`
                                    }
                                    alt="Quoted media"
                                    className="w-10 h-10 object-cover rounded shrink-0 border border-black/10"
                                  />
                                )}
                                <div className="min-w-0 flex-1">
                                  <p className="text-[10px] font-bold text-emerald-700 flex items-center gap-1">
                                    <span>↩️</span> Replying to {msg.quoted_message.sender_type === "AGENT" ? "JWL Stylist / Agent" : "Customer"}
                                  </p>
                                  <p className="text-[11px] text-gray-700 truncate line-clamp-1">
                                    {msg.quoted_message.text || (msg.quoted_message.media_url ? "[Photo / Product]" : "Tagged Message")}
                                  </p>
                                </div>
                              </div>
                            )}

                            {/* Contact Card Message */}
                            {msg.message_type === "contacts" && (
                              <div className="mb-2 p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-gray-900 flex items-center gap-3">
                                <div className="w-10 h-10 rounded-full bg-emerald-600 text-white flex items-center justify-center shrink-0 shadow-xs">
                                  <User className="w-5 h-5" />
                                </div>
                                <div className="min-w-0 flex-1">
                                  <p className="text-xs font-bold text-gray-900 truncate">
                                    {msg.filename || msg.text.trim() || "Shared Contact"}
                                  </p>
                                  {msg.text && msg.text.includes("\n") && (
                                    <p className="text-[11px] font-mono text-emerald-800 truncate">
                                      {msg.text.split("\n")[1]}
                                    </p>
                                  )}
                                  <span className="inline-block mt-0.5 text-[10px] font-semibold text-emerald-700 bg-emerald-100/80 px-1.5 py-0.2 rounded">
                                    WhatsApp Contact
                                  </span>
                                </div>
                              </div>
                            )}

                            {/* Media Rendering */}
                            {msg.media_url && (() => {
                              const rawUrl = msg.media_url;
                              const fullUrl = rawUrl.startsWith("http://") || rawUrl.startsWith("https://") || rawUrl.startsWith("blob:")
                                ? rawUrl
                                : `${getApiBaseUrl().replace(/\/$/, "")}${rawUrl.startsWith("/") ? "" : "/"}${rawUrl}`;

                              return (
                                <div className="mb-2">
                                  {msg.message_type === "image" && (
                                    <div className="rounded-xl overflow-hidden border border-gray-200/60 max-w-sm bg-black/5">
                                      <img
                                        src={fullUrl}
                                        alt={msg.filename || "WhatsApp Image"}
                                        className="max-h-64 w-full object-cover rounded-xl hover:opacity-95 transition cursor-pointer"
                                        onClick={() => window.open(fullUrl, "_blank")}
                                      />
                                    </div>
                                  )}

                                  {msg.message_type === "sticker" && (
                                    <div className="p-1 max-w-[160px] bg-transparent">
                                      <img
                                        src={fullUrl}
                                        alt="WhatsApp Sticker"
                                        className="max-h-36 max-w-[160px] object-contain drop-shadow hover:scale-105 transition cursor-pointer"
                                        onClick={() => window.open(fullUrl, "_blank")}
                                      />
                                    </div>
                                  )}

                                  {msg.message_type === "video" && (
                                    <div className="rounded-xl overflow-hidden border border-gray-200/60 max-w-sm bg-black">
                                      <video
                                        src={fullUrl}
                                        controls
                                        preload="metadata"
                                        playsInline
                                        className="max-h-64 w-full rounded-xl"
                                      />
                                      <div className="p-1.5 bg-black/80 flex items-center justify-between text-[11px] text-gray-300 px-3">
                                        <span className="truncate max-w-[200px]">{msg.filename || "WhatsApp Video"}</span>
                                        <a
                                          href={fullUrl}
                                          target="_blank"
                                          rel="noreferrer"
                                          download={msg.filename || "video.mp4"}
                                          className="text-emerald-400 hover:text-emerald-300 font-semibold flex items-center gap-1"
                                        >
                                          <Download className="w-3.5 h-3.5" /> Open / Download
                                        </a>
                                      </div>
                                    </div>
                                  )}

                                  {msg.message_type === "audio" && (
                                    <div className="py-1 min-w-[220px] sm:min-w-[260px]">
                                      <audio
                                        src={fullUrl}
                                        controls
                                        preload="metadata"
                                        className="w-full h-10 rounded-lg"
                                      />
                                    </div>
                                  )}

                                  {msg.message_type === "document" && (
                                    <a
                                      href={fullUrl}
                                      target="_blank"
                                      rel="noreferrer"
                                      download={msg.filename || "document"}
                                      className="flex items-center gap-3 p-2.5 rounded-xl bg-black/5 hover:bg-black/10 border border-gray-200/60 transition group text-left"
                                    >
                                      <div className="w-10 h-10 rounded-lg bg-emerald-600 text-white flex items-center justify-center shrink-0 shadow-xs">
                                        <FileText className="w-5 h-5" />
                                      </div>
                                      <div className="min-w-0 flex-1">
                                        <p className="text-xs font-bold text-gray-900 truncate">
                                          {msg.filename || "Document Attachment"}
                                        </p>
                                        <p className="text-[10px] text-gray-500 uppercase tracking-wider font-semibold">
                                          Click to download / view
                                        </p>
                                      </div>
                                      <Download className="w-4 h-4 text-gray-400 group-hover:text-emerald-600 shrink-0 transition" />
                                    </a>
                                  )}
                                </div>
                              );
                            })()}

                            {/* Fallback for sticker message without downloaded media_url */}
                            {msg.message_type === "sticker" && !msg.media_url && (
                              <div className="mb-2 p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 flex items-center gap-3">
                                <Smile className="w-6 h-6 text-amber-600 shrink-0" />
                                <div className="min-w-0">
                                  <p className="text-xs font-bold text-amber-900">WhatsApp Sticker</p>
                                  <p className="text-[10px] text-amber-700">Sticker message received from customer</p>
                                </div>
                              </div>
                            )}

                            {/* Text or Caption (omitted if already rendered as contact card or sticker) */}
                            {msg.text && msg.message_type !== "contacts" && !(msg.message_type === "sticker" && !msg.media_url) && (
                              <p className="whitespace-pre-wrap leading-relaxed text-xs md:text-sm">
                                {renderFormattedText(msg.text)}
                              </p>
                            )}

                            {/* Interactive Carousel Cards Component */}
                            {Array.isArray(msg.carousel_cards) && msg.carousel_cards.length > 0 && (
                              <div className="mt-3 pt-2 border-t border-black/10">
                                <div className="flex items-center justify-between mb-2 px-1">
                                  <span className="text-[11px] font-bold text-gray-700 uppercase tracking-wider flex items-center gap-1.5">
                                    WhatsApp Carousel ({msg.carousel_cards.length} Cards)
                                  </span>
                                  <span className="text-[10px] text-gray-600 italic">
                                    Swipe / Scroll horizontally
                                  </span>
                                </div>
                                <div className="flex gap-3 overflow-x-auto pb-2 pt-1 no-scrollbar scroll-smooth snap-x">
                                  {msg.carousel_cards.map((card, cIdx) => {
                                    const cardImgUrl = card.header_url
                                      ? (card.header_url.startsWith("http://") || card.header_url.startsWith("https://")
                                        ? card.header_url
                                        : `${getApiBaseUrl().replace(/\/$/, "")}${card.header_url.startsWith("/") ? "" : "/"}${card.header_url}`)
                                      : (card.header_handle || null);

                                    return (
                                      <div
                                        key={cIdx}
                                        className="snap-start shrink-0 w-56 sm:w-64 rounded-xl border border-gray-200 bg-white shadow-sm overflow-hidden flex flex-col justify-between"
                                      >
                                        <div>
                                          {cardImgUrl ? (
                                            <div className="h-32 sm:h-36 w-full bg-gray-100 overflow-hidden relative group">
                                              <img
                                                src={cardImgUrl}
                                                alt={`Card #${cIdx + 1}`}
                                                className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-105"
                                                onError={(e) => {
                                                  e.target.onerror = null;
                                                  e.target.src = "https://images.unsplash.com/photo-1515562141207-7a88fb7ce338?w=800&q=80";
                                                }}
                                              />
                                              <span className="absolute top-2 left-2 px-1.5 py-0.5 rounded text-[10px] font-bold bg-black/60 text-white backdrop-blur-xs">
                                                #{cIdx + 1}
                                              </span>
                                            </div>
                                          ) : (
                                            <div className="h-28 w-full bg-gray-100 flex items-center justify-center text-gray-600 text-xs font-semibold">
                                              Card #{cIdx + 1}
                                            </div>
                                          )}

                                          <div className="p-2.5">
                                            <p className="text-xs font-medium text-gray-800 line-clamp-3 leading-snug">
                                              {card.body_text || "Featured item"}
                                            </p>
                                          </div>
                                        </div>

                                        {/* Buttons */}
                                        {Array.isArray(card.buttons) && card.buttons.length > 0 && (
                                          <div className="p-2 pt-0 border-t border-gray-100 space-y-1 mt-2">
                                            {card.buttons.map((btn, bIdx) => {
                                              const isUrl = btn.type === "URL" || btn.url;
                                              return isUrl ? (
                                                <a
                                                  key={bIdx}
                                                  href={btn.url || "#"}
                                                  target="_blank"
                                                  rel="noreferrer"
                                                  className="w-full py-1.5 px-2 bg-emerald-50 hover:bg-emerald-100 text-emerald-700 text-[11px] font-bold rounded-lg flex items-center justify-center gap-1 transition truncate"
                                                >
                                                  <span>↗</span> {btn.text || "View Product"}
                                                </a>
                                              ) : (
                                                <div
                                                  key={bIdx}
                                                  className="w-full py-1.5 px-2 bg-gray-50 text-gray-700 text-[11px] font-semibold rounded-lg flex items-center justify-center gap-1 truncate border border-gray-100"
                                                >
                                                  {btn.text || "Quick Reply"}
                                                </div>
                                              );
                                            })}
                                          </div>
                                        )}
                                      </div>
                                    );
                                  })}
                                </div>
                              </div>
                            )}

                            {/* Render Attached Reaction Badge if active */}
                            {msg.reaction && (
                              <div
                                onClick={() => handleReactToMessage && typeof msg.id === "number" && handleReactToMessage(msg.id, msg.reaction)}
                                title="Click to remove reaction"
                                className={`absolute -bottom-2.5 ${isAgent ? "left-3" : "right-3"
                                  } bg-white border border-gray-200/90 shadow-xs rounded-full px-1.5 py-0.5 text-xs flex items-center gap-0.5 cursor-pointer hover:scale-110 transition z-10`}
                              >
                                <span>{msg.reaction}</span>
                              </div>
                            )}

                            <div
                              className={`flex items-center gap-1.5 justify-end mt-1 text-[10px] ${isAgent ? "text-emerald-800/70" : "text-gray-400"
                                }`}
                            >
                              <span>
                                {formatToISTDateTime(msg.created_at)}
                              </span>
                              {isAgent && (
                                <span>
                                  {msg.status === "SENDING" ? (
                                    <Clock className="w-3 h-3 text-gray-400 animate-spin" />
                                  ) : msg.status === "READ" ? (
                                    <CheckCheck className="w-3.5 h-3.5 text-blue-500" title="Read" />
                                  ) : msg.status === "DELIVERED" ? (
                                    <CheckCheck className="w-3.5 h-3.5 text-gray-400" title="Delivered" />
                                  ) : (
                                    <Check className="w-3.5 h-3.5 text-gray-400" title="Sent" />
                                  )}
                                </span>
                              )}
                            </div>
                          </div>
                        </div>
                      </React.Fragment>
                    );
                  })
                )}
                <div ref={messagesEndRef} />
              </div>

              {/* Floating "Jump to Latest" Button when scrolled up */}
              {showScrollBottomBtn && (
                <button
                  type="button"
                  onClick={() => scrollToBottom("smooth")}
                  className="absolute bottom-3 right-5 z-10 px-3 py-1.5 bg-white/95 hover:bg-white text-emerald-800 text-xs font-semibold rounded-full shadow-md border border-emerald-200 hover:border-emerald-300 flex items-center gap-1.5 transition-all cursor-pointer backdrop-blur-xs hover:scale-105"
                  title="Scroll to latest message"
                >
                  <ArrowDown className="w-3.5 h-3.5 text-[#25D366]" />
                  <span>Jump to latest</span>
                </button>
              )}
            </div>

            {/* Quick Reply Suggestions (Max 2 lines, Vertically scrollable) */}
            <div className="px-3.5 py-1.5 bg-gray-50 border-t border-gray-200 flex items-start gap-2 flex-shrink-0 min-w-0 max-w-full">
              <span className="text-[10px] font-bold uppercase text-gray-500 flex items-center gap-1 flex-shrink-0 pt-1">
                <Sparkles className="w-3 h-3 text-[#F5A623]" /> Quick replies:
              </span>
              <div className="flex-1 max-h-[68px] overflow-y-auto flex flex-wrap gap-1.5 pr-1">
                {(serverQuickReplies.length > 0 ? serverQuickReplies : [
                  { id: 1, title: "Welcome & Website", message: "Hello! Welcome to JWL Billion. How can we assist you today?\nVisit our website: https://jwlbillion.com/" },
                  { id: 2, title: "Order Processing", message: "Your order has been confirmed and is being processed for dispatch." },
                  { id: 4, title: "Welcome Discount", message: "Here is your special discount code: WELCOME (7% OFF)" },
                  { id: 5, title: "Order ID Inquiry", message: "Could you please share your Order ID so we can check the status?" }
                ]).map((qr, idx) => {
                  const text = typeof qr === "string" ? qr : (qr.message || qr.title);
                  const label = typeof qr === "string" ? qr : (qr.title || qr.message);
                  return (
                    <button
                      key={qr.id || idx}
                      type="button"
                      onClick={() => {
                        setLocalInputText(text);
                        if (setChatReplyText) setChatReplyText(text);
                        if (replyInputRef.current) {
                          replyInputRef.current.focus();
                        }
                      }}
                      title={text}
                      className="px-2.5 py-1 bg-white hover:bg-emerald-50 hover:text-emerald-700 hover:border-emerald-300 border border-gray-200 rounded-lg text-xs text-gray-700 transition shadow-2xs font-medium cursor-pointer max-w-[280px] truncate leading-tight"
                    >
                      {label}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Hidden native file inputs */}
            <input
              type="file"
              ref={fileInputRef}
              className="hidden"
              onChange={(e) => handleFilePicked(e, selectedFileType)}
            />

            {/* Media Attachment Preview Tray (if file selected) */}
            {selectedFile && (
              <div className="p-3 bg-emerald-50/90 border-t border-emerald-200 flex items-center justify-between gap-3 flex-shrink-0 animate-in fade-in duration-150">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-xl bg-emerald-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                    {selectedFileType === "image" && <ImageIcon className="w-5 h-5" />}
                    {selectedFileType === "video" && <Video className="w-5 h-5" />}
                    {selectedFileType === "audio" && <Music className="w-5 h-5" />}
                    {selectedFileType === "document" && <FileText className="w-5 h-5" />}
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-bold text-gray-900 truncate">
                        {selectedFile.name}
                      </span>
                      <span className="text-[10px] font-semibold text-emerald-800 bg-emerald-100 px-1.5 py-0.2 rounded uppercase">
                        {selectedFileType}
                      </span>
                    </div>
                    <p className="text-[11px] text-gray-500">
                      {(selectedFile.size / 1024).toFixed(1)} KB • Ready to send via WhatsApp
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedFile(null);
                      setMediaCaption("");
                    }}
                    className="p-1.5 text-gray-400 hover:text-red-600 hover:bg-white rounded-lg transition"
                    title="Cancel attachment"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>
            )}

            {/* Chat Input Bar (Sticky Fixed at bottom of chat) */}
            <div className="p-2 sm:p-3 bg-white border-t border-gray-200 relative flex-shrink-0 min-w-0 w-full pb-[max(env(safe-area-inset-bottom,0px),16px)] z-20">
              {/* Attachment Popup Menu */}
              {showAttachMenu && (
                <div className="absolute bottom-16 left-4 z-30 bg-white border border-gray-200 rounded-2xl shadow-xl p-2 flex flex-col gap-1 w-52 animate-in fade-in slide-in-from-bottom-2 duration-150">
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedFileType("document");
                      fileInputRef.current.accept = ".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.csv";
                      fileInputRef.current.click();
                    }}
                    className="flex items-center gap-2.5 px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-emerald-50 hover:text-emerald-800 rounded-xl transition text-left cursor-pointer"
                  >
                    <div className="w-7 h-7 rounded-lg bg-indigo-100 text-indigo-600 flex items-center justify-center shrink-0">
                      <FileText className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="font-bold text-gray-900">Document / PDF</p>
                      <p className="text-[10px] text-gray-400">PDF, Word, Excel, TXT</p>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setSelectedFileType("image");
                      fileInputRef.current.accept = "image/*";
                      fileInputRef.current.click();
                    }}
                    className="flex items-center gap-2.5 px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-emerald-50 hover:text-emerald-800 rounded-xl transition text-left cursor-pointer"
                  >
                    <div className="w-7 h-7 rounded-lg bg-emerald-100 text-emerald-600 flex items-center justify-center shrink-0">
                      <ImageIcon className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="font-bold text-gray-900">Image / Photo</p>
                      <p className="text-[10px] text-gray-400">PNG, JPG, WEBP</p>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setSelectedFileType("video");
                      fileInputRef.current.accept = "video/mp4,video/3gpp";
                      fileInputRef.current.click();
                    }}
                    className="flex items-center gap-2.5 px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-emerald-50 hover:text-emerald-800 rounded-xl transition text-left cursor-pointer"
                  >
                    <div className="w-7 h-7 rounded-lg bg-red-100 text-red-600 flex items-center justify-center shrink-0">
                      <Video className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="font-bold text-gray-900">Video Clip</p>
                      <p className="text-[10px] text-gray-400">MP4, 3GP</p>
                    </div>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      setSelectedFileType("audio");
                      fileInputRef.current.accept = "audio/*";
                      fileInputRef.current.click();
                    }}
                    className="flex items-center gap-2.5 px-3 py-2 text-xs font-semibold text-gray-700 hover:bg-emerald-50 hover:text-emerald-800 rounded-xl transition text-left cursor-pointer"
                  >
                    <div className="w-7 h-7 rounded-lg bg-amber-100 text-amber-600 flex items-center justify-center shrink-0">
                      <Music className="w-4 h-4" />
                    </div>
                    <div>
                      <p className="font-bold text-gray-900">Audio / Voice Note</p>
                      <p className="text-[10px] text-gray-400">MP3, AAC, OGG</p>
                    </div>
                  </button>
                </div>
              )}

              {/* Replying / Tagged Message Preview Bar */}
              {replyingToMessage && (
                <div className="mb-2 p-2 rounded-xl bg-emerald-50 border-l-4 border-emerald-500 border border-emerald-200 text-xs flex items-center justify-between gap-2 shadow-xs animate-in fade-in slide-in-from-bottom-2">
                  <div className="flex items-center gap-2 min-w-0">
                    {replyingToMessage.media_url && (
                      <img
                        src={
                          replyingToMessage.media_url.startsWith("http")
                            ? replyingToMessage.media_url
                            : `${getApiBaseUrl().replace(/\/$/, "")}${replyingToMessage.media_url.startsWith("/") ? "" : "/"}${replyingToMessage.media_url}`
                        }
                        alt="Replying media preview"
                        className="w-9 h-9 object-cover rounded shrink-0 border border-emerald-200"
                      />
                    )}
                    <div className="min-w-0">
                      <p className="text-[11px] font-bold text-emerald-800 flex items-center gap-1">
                        <Reply className="w-3 h-3 text-emerald-600" />
                        <span>Replying to {replyingToMessage.sender_type === "AGENT" ? "Store / Stylist" : "Customer"}</span>
                      </p>
                      <p className="text-[11px] text-gray-700 truncate line-clamp-1">
                        {replyingToMessage.text || (replyingToMessage.media_url ? "[Photo / Product]" : "Tagged Message")}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setReplyingToMessage(null)}
                    className="p-1 rounded-full text-gray-400 hover:text-gray-700 hover:bg-gray-200 transition shrink-0"
                    title="Cancel reply"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              )}

              {/* Form Bar */}
              <div className="flex items-end gap-2 min-w-0 w-full">
                {/* Paperclip Button */}
                <button
                  type="button"
                  onClick={() => setShowAttachMenu((prev) => !prev)}
                  className={`p-2.5 rounded-xl border transition cursor-pointer shrink-0 mb-0.5 ${showAttachMenu || selectedFile
                      ? "bg-emerald-100 text-emerald-800 border-emerald-300"
                      : "bg-gray-100 text-gray-600 hover:text-gray-900 hover:bg-gray-200 border-gray-200"
                    }`}
                  title="Attach document, image, video or audio"
                >
                  <Paperclip className="w-4 h-4" />
                </button>

                {/* Recording Active Bar */}
                {isRecording ? (
                  <div className="flex-1 flex items-center justify-between bg-red-50 border border-red-200 rounded-xl px-4 py-2 animate-pulse">
                    <div className="flex items-center gap-2.5">
                      <div className="w-3 h-3 rounded-full bg-red-600 animate-ping" />
                      <span className="text-xs font-bold text-red-700">
                        Recording {Math.floor(recordingSeconds / 60)}:
                        {(recordingSeconds % 60).toString().padStart(2, "0")}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => stopVoiceRecording(false)}
                        className="px-2.5 py-1 text-xs font-medium text-gray-600 hover:text-red-700 hover:bg-red-100 rounded-lg transition"
                        title="Cancel voice recording"
                      >
                        Cancel
                      </button>
                      <button
                        type="button"
                        onClick={() => stopVoiceRecording(true)}
                        className="px-3 py-1 bg-red-600 hover:bg-red-700 text-white rounded-lg text-xs font-bold shadow-xs transition flex items-center gap-1"
                        title="Finish and send voice note"
                      >
                        <Send className="w-3 h-3" /> Send
                      </button>
                    </div>
                  </div>
                ) : (
                  <ChatInputBox
                    selectedFile={selectedFile}
                    mediaCaption={mediaCaption}
                    setMediaCaption={setMediaCaption}
                    chatSending={chatSending}
                    handlePaste={handlePaste}
                    handleSendChatMessage={handleSendChatMessage}
                    handleSendMediaSubmit={handleSendMediaSubmit}
                    startVoiceRecording={startVoiceRecording}
                    scrollToBottom={scrollToBottom}
                    isNearBottomRef={isNearBottomRef}
                    selectedFileType={selectedFileType}
                    replyInputRef={replyInputRef}
                    initialText={localInputText}
                    replyingToMessage={replyingToMessage}
                    onClearReplyingTo={() => setReplyingToMessage(null)}
                  />
                )}
              </div>
            </div>
          </div>
        ) : (
          <div className="hidden md:flex flex-1 flex-col items-center justify-center p-8 text-center bg-gray-50/50 relative">
            {chatListCollapsed && (
              <button
                onClick={() => setChatListCollapsed(false)}
                className="absolute top-4 left-4 px-3 py-1.5 bg-white border border-gray-200 hover:bg-gray-50 text-gray-700 rounded-lg transition flex items-center gap-1.5 text-xs font-semibold shadow-xs cursor-pointer"
              >
                <ChevronRight className="w-4 h-4" />
                <span>Show Chats</span>
              </button>
            )}
            <div className="w-16 h-16 rounded-2xl bg-emerald-100 text-[#25D366] flex items-center justify-center mb-4 shadow-xs">
              <MessageSquare className="w-8 h-8" />
            </div>
            <h3 className="text-base font-bold text-gray-900">Select a Conversation</h3>
            <p className="text-xs text-gray-500 max-w-sm mt-1 leading-relaxed">
              Choose a customer from the conversation list to view their full message history and reply directly via WhatsApp Cloud API.
            </p>
          </div>
        )}
      </div>

      {/* WhatsApp Voice Calling Permission & Dial Modal */}
      {callModalOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 shadow-2xl border border-gray-100 flex flex-col gap-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <div className="w-10 h-10 rounded-xl bg-emerald-100 text-emerald-600 flex items-center justify-center">
                  <PhoneCall className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="font-bold text-gray-900 text-base">WhatsApp Voice Calling</h3>
                  <p className="text-xs text-gray-500 font-mono">{selectedChatPhone}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setCallModalOpen(false)}
                className="text-gray-400 hover:text-gray-600 p-1 rounded-lg hover:bg-gray-100 cursor-pointer text-lg font-bold"
              >
                ✕
              </button>
            </div>

            <div className="bg-emerald-50/70 border border-emerald-200/60 rounded-xl p-3.5 text-xs text-emerald-900 leading-relaxed">
              Calls placed here will ring directly on the customer's WhatsApp application from your verified WhatsApp business profile (<strong>+91 88660 22206</strong>).
            </div>

            {callPermStatus === "granted" ? (
              <div className="flex flex-col gap-3 py-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-emerald-700 bg-emerald-100/70 px-3 py-2 rounded-lg">
                  <CheckCheck className="w-4 h-4 text-emerald-600 shrink-0" />
                  <span>Call Permission is Active! Ready to connect.</span>
                </div>
                <p className="text-xs text-gray-600 leading-relaxed">
                  Your microphone will be used to stream audio directly into the customer's WhatsApp call.
                </p>

                {callStatusMsg && (
                  <div className="text-xs p-2.5 rounded-lg bg-gray-100 text-gray-800 font-medium animate-pulse">
                    {callStatusMsg}
                  </div>
                )}

                {isCalling ? (
                  <div className="flex flex-col gap-3 pt-2">
                    <div className="text-center font-mono text-base font-bold text-emerald-600 bg-emerald-50 py-1.5 rounded-lg border border-emerald-100">
                      Duration: {Math.floor(callDuration / 60).toString().padStart(2, "0")}:{(callDuration % 60).toString().padStart(2, "0")}
                    </div>

                    {/* Speakerphone Toggle (Loud Speaker / Ear Speaker) */}
                    <div className="flex items-center justify-center gap-2">
                      <button
                        type="button"
                        onClick={toggleSpeakerphone}
                        className={`flex-1 py-2 px-3 rounded-xl border text-xs font-semibold flex items-center justify-center gap-2 transition cursor-pointer ${isSpeakerOn
                            ? "bg-emerald-50 border-emerald-300 text-emerald-800 shadow-xs"
                            : "bg-gray-100 border-gray-200 text-gray-700 hover:bg-gray-200"
                          }`}
                        title={isSpeakerOn ? "Speaker is LOUD. Tap for earpiece/quiet" : "Speaker is normal/earpiece. Tap for LOUD speaker"}
                      >
                        {isSpeakerOn ? (
                          <>
                            <Volume2 className="w-4 h-4 text-emerald-600" />
                            <span>Loud Speaker: <strong>ON</strong></span>
                          </>
                        ) : (
                          <>
                            <Volume1 className="w-4 h-4 text-gray-500" />
                            <span>Loud Speaker: <strong>OFF</strong></span>
                          </>
                        )}
                      </button>
                    </div>

                    <button
                      type="button"
                      onClick={handleEndCall}
                      className="w-full py-2.5 bg-red-600 hover:bg-red-700 text-white font-bold text-sm rounded-xl shadow-sm transition flex items-center justify-center gap-2 cursor-pointer"
                    >
                      <Ban className="w-4 h-4" />
                      End Call
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={handleStartWhatsAppCall}
                    className="w-full py-2.5 bg-[#25D366] hover:bg-[#1EBE5D] text-white font-bold text-sm rounded-xl shadow-sm transition flex items-center justify-center gap-2 cursor-pointer"
                  >
                    <PhoneCall className="w-4 h-4" />
                    Start WhatsApp Call
                  </button>
                )}
                {/* Hidden audio element to play remote customer voice */}
                <audio ref={remoteAudioRef} autoPlay playsInline className="hidden" />
              </div>
            ) : (
              <div className="flex flex-col gap-3 py-1">
                <div className="text-xs text-gray-600 leading-relaxed">
                  Meta's anti-spam policy requires the customer to allow outbound calls. Tap below to send a <strong>Call Permission Request</strong> interactive card to their WhatsApp chat.
                </div>
                {callStatusMsg && (
                  <div className="text-xs p-2.5 rounded-lg bg-gray-100 text-gray-800 font-medium">
                    {callStatusMsg}
                  </div>
                )}
                <div className="flex items-center gap-2 pt-2">
                  <button
                    type="button"
                    onClick={handleSendCallPermissionRequest}
                    className="flex-1 py-2.5 bg-emerald-600 hover:bg-emerald-700 text-white font-bold text-xs rounded-xl shadow-sm transition flex items-center justify-center gap-2 cursor-pointer"
                  >
                    <Send className="w-3.5 h-3.5" />
                    Send Call Request (WhatsApp)
                  </button>
                  <button
                    type="button"
                    onClick={() => setCallModalOpen(false)}
                    className="px-4 py-2.5 border border-gray-200 text-gray-600 text-xs font-semibold rounded-xl hover:bg-gray-50 cursor-pointer"
                  >
                    Close
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Customer Profile & Actions Drawer / Modal */}
      {profileDrawerOpen && selectedChatPhone && (
        <div id="profile-drawer-container" className="fixed inset-0 z-50 bg-black/50 backdrop-blur-xs flex items-center justify-center sm:justify-end p-0 sm:p-4">
          <div
            className="fixed inset-0"
            onClick={() => setProfileDrawerOpen(false)}
          ></div>
          <div className="relative bg-white w-full sm:max-w-md h-full sm:h-auto sm:max-h-[92vh] sm:rounded-2xl shadow-2xl flex flex-col z-10 overflow-hidden animate-in fade-in slide-in-from-bottom-6 sm:slide-in-from-right-8 duration-200">
            {(() => {
              const activeConv = chatConversations.find(
                (c) => c.customer_phone === selectedChatPhone
              );
              const matchingContact = contacts.find(
                (c) => c.phone === selectedChatPhone
              );
              const isBlocked = optOuts.some(
                (o) => o.phone === selectedChatPhone || o.phone === selectedChatPhone.replace("+", "")
              );
              const order = activeConv?.last_order || matchingContact?.custom_attributes?.last_order;

              return (
                <div className="flex flex-col h-full overflow-y-auto">
                  {/* Top Bar with Safe Area Inset Padding so it is never hidden behind notch/status bar */}
                  <div className="px-5 pt-[max(env(safe-area-inset-top,0px),16px)] pb-3.5 border-b border-gray-100 flex items-center justify-between sticky top-0 bg-white/95 backdrop-blur-sm z-20 shadow-2xs">
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setProfileDrawerOpen(false)}
                        className="p-1.5 -ml-1 text-gray-700 hover:bg-gray-100 rounded-lg transition cursor-pointer"
                        title="Back to chat"
                      >
                        <ChevronLeft className="w-5 h-5" />
                      </button>
                      <h3 className="font-bold text-base text-gray-900 leading-none">Contact Details</h3>
                    </div>
                    <button
                      type="button"
                      onClick={() => setProfileDrawerOpen(false)}
                      className="p-1.5 text-gray-400 hover:text-gray-700 rounded-full hover:bg-gray-100 transition cursor-pointer"
                      title="Close"
                    >
                      <X className="w-5 h-5" />
                    </button>
                  </div>

                  {/* Profile Hero */}
                  <div className="p-6 bg-gradient-to-b from-emerald-50/60 to-transparent flex flex-col items-center text-center border-b border-gray-100">
                    <div className="w-20 h-20 rounded-full bg-[#25D366] text-white flex items-center justify-center font-extrabold text-2xl shadow-md mb-3">
                      {activeConv?.customer_name
                        ? activeConv.customer_name.charAt(0).toUpperCase()
                        : "C"}
                    </div>
                    <div className="flex items-center gap-1.5 justify-center flex-wrap">
                      <h4 className="font-extrabold text-lg text-gray-900">
                        {activeConv?.customer_name || matchingContact?.name || "Customer"}
                      </h4>
                      {(matchingContact?.total_orders || activeConv?.total_orders || 0) >= 5 && (
                        <span className="px-2 py-0.5 bg-amber-100 text-amber-800 font-bold rounded-full text-[11px] flex items-center gap-1">
                          <Star className="w-3 h-3 fill-amber-500 text-amber-500" /> VIP
                        </span>
                      )}
                    </div>
                    <p className="font-mono text-sm text-gray-600 mt-0.5">{selectedChatPhone}</p>
                    {(matchingContact?.city || activeConv?.customer_city) && (
                      <p className="text-xs text-gray-500 flex items-center gap-1 mt-1">
                        <MapPin className="w-3.5 h-3.5 text-emerald-600" />
                        {matchingContact?.city || activeConv?.customer_city}
                      </p>
                    )}

                    {/* Fast Quick Action Buttons */}
                    <div className="grid grid-cols-3 gap-2 w-full mt-5">
                      <a
                        href={`tel:${selectedChatPhone}`}
                        className="py-2.5 px-3 bg-white border border-gray-200 hover:border-emerald-300 hover:bg-emerald-50 rounded-xl transition flex flex-col items-center justify-center gap-1 text-gray-700 shadow-2xs"
                      >
                        <Phone className="w-4 h-4 text-emerald-600" />
                        <span className="text-[11px] font-semibold">Call</span>
                      </a>
                      <button
                        type="button"
                        onClick={() => {
                          setProfileDrawerOpen(false);
                          setCallModalOpen(true);
                          setCallStatusMsg("");
                        }}
                        className="py-2.5 px-3 bg-white border border-gray-200 hover:border-emerald-300 hover:bg-emerald-50 rounded-xl transition flex flex-col items-center justify-center gap-1 text-gray-700 shadow-2xs cursor-pointer"
                      >
                        <PhoneCall className="w-4 h-4 text-[#25D366]" />
                        <span className="text-[11px] font-semibold">WA Call</span>
                      </button>
                      <a
                        href={`https://wa.me/${selectedChatPhone.replace("+", "")}`}
                        target="_blank"
                        rel="noreferrer"
                        className="py-2.5 px-3 bg-white border border-gray-200 hover:border-emerald-300 hover:bg-emerald-50 rounded-xl transition flex flex-col items-center justify-center gap-1 text-gray-700 shadow-2xs"
                      >
                        <ExternalLink className="w-4 h-4 text-emerald-700" />
                        <span className="text-[11px] font-semibold">WhatsApp</span>
                      </a>
                    </div>
                  </div>

                  {/* Customer Information Cards */}
                  <div className="p-5 space-y-4 flex-1">
                    {/* Orders Summary */}
                    <div className="bg-gray-50 rounded-xl p-4 border border-gray-100">
                      <div className="flex items-center justify-between mb-2">
                        <span className="text-xs font-semibold text-gray-500 uppercase tracking-wider flex items-center gap-1.5">
                          <Package className="w-3.5 h-3.5 text-gray-400" />
                          Orders History
                        </span>
                        <span className="text-xs font-bold px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800">
                          {matchingContact?.total_orders ?? activeConv?.total_orders ?? 0} Orders
                        </span>
                      </div>

                      {order ? (
                        <div className="mt-2.5 p-3 bg-white rounded-lg border border-amber-200 shadow-2xs text-xs space-y-1">
                          <div className="flex items-center justify-between font-bold text-gray-900">
                            <span>Last Order: #{order.order_number || order.order_id}</span>
                            {order.total_price && (
                              <span className="text-emerald-700">{order.currency || "₹"}{order.total_price}</span>
                            )}
                          </div>
                          {order.items_summary && (
                            <p className="text-gray-600 text-[11px] line-clamp-2">{order.items_summary}</p>
                          )}
                        </div>
                      ) : (
                        <p className="text-xs text-gray-400 mt-1">No recorded store orders yet.</p>
                      )}
                    </div>

                    {/* Management & Safety */}
                    <div className="space-y-2 pt-2">
                      <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider px-1">
                        AI Automation Control
                      </span>

                      {/* AI Toggle in Profile Drawer */}
                      <button
                        type="button"
                        onClick={() => handleToggleCustomerAi(selectedChatPhone, activeConv?.ai_disabled)}
                        disabled={aiToggling}
                        className={`w-full py-2.5 px-4 rounded-xl border text-xs font-bold transition flex items-center justify-between cursor-pointer ${
                          activeConv?.ai_disabled
                            ? "bg-amber-50 border-amber-300 text-amber-900 hover:bg-amber-100"
                            : "bg-emerald-50 border-emerald-300 text-emerald-900 hover:bg-emerald-100"
                        }`}
                      >
                        <span className="flex items-center gap-2">
                          <Sparkles className={`w-4 h-4 ${activeConv?.ai_disabled ? "text-amber-600" : "text-[#25D366]"}`} />
                          {activeConv?.ai_disabled ? "Enable AI Assistant Reply" : "Disable AI Assistant Reply"}
                        </span>
                        <span className={`px-2 py-0.5 rounded text-[10px] font-bold ${activeConv?.ai_disabled ? "bg-amber-200 text-amber-900" : "bg-emerald-200 text-emerald-900"}`}>
                          {activeConv?.ai_disabled ? "Paused" : "Active"}
                        </span>
                      </button>
                    </div>

                    {/* Dangerous Actions */}
                    <div className="space-y-2 pt-2">
                      <span className="text-[11px] font-bold text-gray-400 uppercase tracking-wider px-1">
                        Management & Safety
                      </span>

                      {/* Block / DND */}
                      <button
                        type="button"
                        onClick={() => {
                          if (handleBlockContact) {
                            handleBlockContact(selectedChatPhone, isBlocked);
                          }
                        }}
                        className={`w-full py-2.5 px-4 rounded-xl border text-xs font-bold transition flex items-center justify-between cursor-pointer ${
                          isBlocked
                            ? "bg-red-50 border-red-300 text-red-700 hover:bg-red-100"
                            : "bg-white border-gray-200 text-gray-700 hover:bg-red-50 hover:text-red-700 hover:border-red-200"
                        }`}
                      >
                        <span className="flex items-center gap-2">
                          <Ban className="w-4 h-4 text-red-600" />
                          {isBlocked ? "Unblock Contact (Remove from DND)" : "Block Contact (Add to DND)"}
                        </span>
                        <span className="text-[10px] text-gray-400 font-normal">
                          {isBlocked ? "Currently Blocked" : "Active"}
                        </span>
                      </button>

                      {/* Delete Conversation */}
                      {handleDeleteConversation && (
                        <button
                          type="button"
                          onClick={() => {
                            setProfileDrawerOpen(false);
                            handleDeleteConversation(selectedChatPhone);
                          }}
                          className="w-full py-2.5 px-4 rounded-xl border border-gray-200 bg-white hover:bg-red-50 text-red-600 hover:border-red-200 text-xs font-bold transition flex items-center justify-between cursor-pointer"
                        >
                          <span className="flex items-center gap-2">
                            <Trash2 className="w-4 h-4 text-red-500" />
                            Delete Conversation
                          </span>
                          <span className="text-[10px] text-gray-400 font-normal">Permanent</span>
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })()}
          </div>
        </div>
      )}
    </div>
  );
}
