'use client';

import { isTopmostDialog, registerDialog } from '@/lib/dialog-layer';

import React, { useEffect, useCallback, useId, useRef, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { cn } from '@/lib/utils';
import { Button } from './Button';
import { AdminIcon } from '@/components/admin/AdminIcon';

export interface ModalProps {
  isOpen?: boolean;
  onClose: () => void;
  title?: string;
  titleAccessory?: React.ReactNode;
  description?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl' | '2xl' | '3xl' | 'full';
  closeOnOverlay?: boolean;
  showCloseButton?: boolean;
  closeLabel?: string;
  className?: string;
  initialFocusRef?: RefObject<HTMLElement | null>;
  returnFocusRef?: RefObject<HTMLElement | null>;
}

/**
 * 模态框组件 - 对话框/弹窗
 *
 * @example
 * <Modal isOpen={isOpen} onClose={handleClose} title="Confirm">
 *   <p>Are you sure?</p>
 * </Modal>
 */
export function Modal({
  isOpen = false,
  onClose,
  title,
  titleAccessory,
  description,
  children,
  footer,
  size = 'md',
  closeOnOverlay = true,
  showCloseButton = true,
  closeLabel = 'Close modal',
  className,
  initialFocusRef,
  returnFocusRef,
}: ModalProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const previousActiveElementRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  const titleId = useId();
  const descriptionId = useId();

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  // Keep keyboard focus inside the active dialog and return it to the trigger.
  // onClose is read via ref so unstable parent callbacks (common with inline
  // handlers) do not re-run this effect on every keystroke and steal focus.
  useEffect(() => {
    if (!isOpen) return;
    const unregisterDialog = registerDialog(dialogRef.current);
    const returnFocusTarget = returnFocusRef?.current;

    previousActiveElementRef.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;

    const focusableSelector = [
      'a[href]',
      'button:not([disabled])',
      'input:not([disabled])',
      'select:not([disabled])',
      'textarea:not([disabled])',
      '[tabindex]:not([tabindex="-1"])',
    ].join(',');
    const visibleFocusableElements = () => Array.from(
      dialogRef.current?.querySelectorAll<HTMLElement>(focusableSelector) || []
    ).filter((element) => element.getClientRects().length > 0 && element.getAttribute('aria-hidden') !== 'true');

    const focusFrame = window.requestAnimationFrame(() => {
      const focusableElements = visibleFocusableElements();
      const initialTarget = initialFocusRef?.current;
      const preferred = focusableElements.find((element) => element === initialTarget) || focusableElements.find((element) => (
        element instanceof HTMLInputElement
        || element instanceof HTMLTextAreaElement
        || element instanceof HTMLSelectElement
      )) || focusableElements[0] || dialogRef.current;
      preferred?.focus();
      // Avoid select-all on open: it fights CJK IME composition and feels like the field won't accept input.
      if (
        preferred instanceof HTMLInputElement
        && (preferred.type === 'text' || preferred.type === 'search' || preferred.type === '' || !preferred.type)
      ) {
        const end = preferred.value.length;
        try {
          preferred.setSelectionRange(end, end);
        } catch {
          // Some input types reject setSelectionRange; focus alone is enough.
        }
      }
    });

    const handleDialogKeyDown = (event: KeyboardEvent) => {
      if (!isTopmostDialog(dialogRef.current)) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        onCloseRef.current();
        return;
      }

      if (event.key !== 'Tab') {
        return;
      }

      const focusableElements = visibleFocusableElements();
      if (focusableElements.length === 0) {
        event.preventDefault();
        dialogRef.current?.focus();
        return;
      }

      const firstElement = focusableElements[0];
      const lastElement = focusableElements[focusableElements.length - 1];
      if (event.shiftKey && document.activeElement === firstElement) {
        event.preventDefault();
        lastElement.focus();
      } else if (!event.shiftKey && document.activeElement === lastElement) {
        event.preventDefault();
        firstElement.focus();
      }
    };

    document.addEventListener('keydown', handleDialogKeyDown);
    return () => {
      unregisterDialog();
      window.cancelAnimationFrame(focusFrame);
      document.removeEventListener('keydown', handleDialogKeyDown);
      if (returnFocusTarget) {
        returnFocusTarget.focus();
      } else {
        previousActiveElementRef.current?.focus();
      }
      previousActiveElementRef.current = null;
    };
  }, [isOpen, initialFocusRef, returnFocusRef]);

  // Preserve the previous body scroll state while the dialog is active.
  useEffect(() => {
    if (!isOpen) return;

    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.body.style.overflow = previousOverflow;
    };
  }, [isOpen]);

  const handleOverlayClick = useCallback(() => {
    if (closeOnOverlay) {
      onClose();
    }
  }, [closeOnOverlay, onClose]);

  if (!isOpen) return null;

  const sizeStyles = {
    sm: 'max-w-sm',
    md: 'max-w-md',
    lg: 'max-w-lg',
    xl: 'max-w-xl',
    '2xl': 'max-w-4xl',
    '3xl': 'max-w-3xl',
    full: 'max-w-[calc(100vw-2rem)] h-[calc(100vh-2rem)]',
  };

  return createPortal(
    <div
      ref={dialogRef}
      className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby={title ? titleId : undefined}
      aria-describedby={description ? descriptionId : undefined}
      tabIndex={-1}
    >
      {/* 遮罩层 */}
      <div
        className="fixed inset-0 bg-black/50 backdrop-blur-sm transition-opacity"
        onClick={handleOverlayClick}
        aria-hidden="true"
      />

      {/* 模态框内容 */}
      <div
        className={cn(
          'relative z-10 w-full rounded-xl bg-white dark:bg-gray-900 shadow-2xl',
          'border border-gray-200 dark:border-gray-800',
          'flex flex-col max-h-full',
          sizeStyles[size],
          className
        )}
      >
        {/* 头部 */}
        {(title || showCloseButton) && (
          <div className="flex items-start justify-between px-6 py-4 border-b border-gray-200 dark:border-gray-800">
            <div className="flex-1 min-w-0">
              {(title || titleAccessory) && (
                <div className="flex min-w-0 items-center gap-1.5">
                  {title && (
                    <h2
                      id={titleId}
                      className="text-lg font-semibold text-gray-900 dark:text-gray-100"
                    >
                      {title}
                    </h2>
                  )}
                  {titleAccessory}
                </div>
              )}
              {description && (
                <p id={descriptionId} className="mt-1 text-sm text-gray-600 dark:text-gray-400">
                  {description}
                </p>
              )}
            </div>
            {showCloseButton && (
              <button
                onClick={onClose}
                className="flex-shrink-0 p-1 text-gray-400 hover:text-gray-600 dark:hover:text-gray-300 rounded-lg hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
                aria-label={closeLabel}
              >
                <AdminIcon name="close" size={20} />
              </button>
            )}
          </div>
        )}

        {/* 主体内容 */}
        <div className="flex-1 overflow-y-auto px-6 py-4">{children}</div>

        {/* 底部操作区 */}
        {footer && (
          <div className="flex items-center justify-end gap-2 px-6 py-4 border-t border-gray-200 dark:border-gray-800">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body
  );
}

/**
 * 模态框确认对话框
 */
export interface ConfirmModalProps extends Omit<ModalProps, 'children' | 'footer'> {
  message: string;
  children?: React.ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: 'default' | 'danger';
  onConfirm: () => void;
}

export function ConfirmModal({
  message,
  children,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'default',
  onConfirm,
  onClose,
  ...modalProps
}: ConfirmModalProps) {
  const handleConfirm = useCallback(() => {
    onConfirm();
    onClose();
  }, [onConfirm, onClose]);

  return (
    <Modal
      {...modalProps}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            {cancelLabel}
          </Button>
          <Button variant={variant === 'danger' ? 'danger' : 'primary'} onClick={handleConfirm}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-sm text-gray-600 dark:text-gray-400">{message}</p>
        {children}
      </div>
    </Modal>
  );
}
