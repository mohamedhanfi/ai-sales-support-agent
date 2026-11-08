"use client";

import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react";

import { demoUser, initialConversations, initialProducts } from "@/lib/demo-data";
import type { Conversation, Message, Product } from "@/lib/types";

let messageSequence = 0;

function nextMessage(sender: Message["sender"], text: string): Message {
  messageSequence += 1;
  return {
    id: `local-${Date.now()}-${messageSequence}`,
    sender,
    text,
    at: "الآن",
  };
}

interface DemoDataValue {
  conversations: Conversation[];
  products: Product[];
  attentionCount: number;
  assignConversation: (id: number) => void;
  returnToAi: (id: number) => void;
  resolveConversation: (id: number) => void;
  sendHumanReply: (id: number, text: string) => void;
}

const DemoDataContext = createContext<DemoDataValue | null>(null);

export function DemoDataProvider({ children }: { children: React.ReactNode }) {
  const [conversations, setConversations] =
    useState<Conversation[]>(initialConversations);

  const updateConversation = useCallback(
    (id: number, update: (conversation: Conversation) => Conversation) => {
      setConversations((current) =>
        current.map((conversation) =>
          conversation.id === id ? update(conversation) : conversation,
        ),
      );
    },
    [],
  );

  const assignConversation = useCallback(
    (id: number) => {
      updateConversation(id, (conversation) => ({
        ...conversation,
        status: "HUMAN_HANDLING",
        assignee: demoUser.name,
        updatedAt: "الآن",
        messages: [
          ...conversation.messages,
          nextMessage("system", `${demoUser.name} استلمت المحادثة`),
        ],
      }));
    },
    [updateConversation],
  );

  const returnToAi = useCallback(
    (id: number) => {
      updateConversation(id, (conversation) => ({
        ...conversation,
        status: "AI_HANDLING",
        assignee: null,
        updatedAt: "الآن",
        messages: [
          ...conversation.messages,
          nextMessage("system", "المحادثة رجعت للـ AI"),
        ],
      }));
    },
    [updateConversation],
  );

  const resolveConversation = useCallback(
    (id: number) => {
      updateConversation(id, (conversation) => ({
        ...conversation,
        status: "RESOLVED",
        assignee: conversation.assignee,
        updatedAt: "الآن",
        messages: [
          ...conversation.messages,
          nextMessage("system", `${demoUser.name} قفلت المحادثة`),
        ],
      }));
    },
    [updateConversation],
  );

  const sendHumanReply = useCallback(
    (id: number, text: string) => {
      const trimmed = text.trim();
      if (!trimmed) {
        return;
      }

      updateConversation(id, (conversation) => {
        if (conversation.status !== "HUMAN_HANDLING") {
          return conversation;
        }

        return {
          ...conversation,
          updatedAt: "الآن",
          messages: [
            ...conversation.messages,
            nextMessage("human", trimmed),
          ],
        };
      });
    },
    [updateConversation],
  );

  const attentionCount = useMemo(
    () =>
      conversations.filter((conversation) => conversation.status === "NEEDS_ATTENTION")
        .length,
    [conversations],
  );

  const value = useMemo<DemoDataValue>(
    () => ({
      conversations,
      products: initialProducts,
      attentionCount,
      assignConversation,
      returnToAi,
      resolveConversation,
      sendHumanReply,
    }),
    [
      conversations,
      attentionCount,
      assignConversation,
      returnToAi,
      resolveConversation,
      sendHumanReply,
    ],
  );

  return (
    <DemoDataContext.Provider value={value}>
      {children}
    </DemoDataContext.Provider>
  );
}

export function useDemoData(): DemoDataValue {
  const value = useContext(DemoDataContext);

  if (!value) {
    throw new Error("useDemoData must be used inside DemoDataProvider");
  }

  return value;
}
