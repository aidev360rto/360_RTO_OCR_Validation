function initializeModalHTML() {
    if (document.getElementById('adminConfirmModal')) return;

    const modalHTML = `
        <!-- Confirmation Modal -->
        <div id="adminConfirmModal" class="modal">
            <div class="modal-content admin-modal-enhanced" style="max-width: 440px;">
                <button class="close-modal-absolute" onclick="closeConfirmModal()">&times;</button>
                <div class="modal-header-centered">
                    <div class="modal-icon-wrapper" id="confirmModalIconWrapper">
                        <i class="fas fa-exclamation-circle" id="confirmModalIcon"></i>
                    </div>
                </div>
                <div class="modal-body-centered">
                    <p id="confirmModalMessage"></p>
                </div>
                <div class="modal-footer-centered">
                    <button id="cancelModalBtn" class="btn btn-secondary modal-btn-cancel" onclick="closeConfirmModal()">
                        Cancel
                    </button>
                    <button id="confirmModalBtn" class="btn btn-primary modal-btn-confirm">
                        Confirm
                    </button>
                </div>
            </div>
        </div>

        <!-- Notification Modal -->
        <div id="adminNotifyModal" class="modal">
            <div class="modal-content admin-modal-enhanced" style="max-width: 400px;">
                <button class="close-modal-absolute" onclick="closeNotifyModal()">&times;</button>
                <div class="modal-header-centered">
                    <div class="modal-icon-wrapper" id="notifyModalIconWrapper">
                        <i class="fas fa-info-circle" id="notifyModalIcon"></i>
                    </div>
                    <h2 id="notifyModalTitle">Notification</h2>
                </div>
                <div class="modal-body-centered">
                    <p id="notifyModalMessage"></p>
                </div>
                <div class="modal-footer-centered single-btn">
                    <button class="btn btn-primary modal-btn-ok" onclick="closeNotifyModal()">
                        OK
                    </button>
                </div>
            </div>
        </div>

        <style>
            .admin-modal-enhanced {
                animation: modalSlideIn 0.3s cubic-bezier(0.16, 1, 0.3, 1);
                box-shadow: 0 25px 50px -12px rgba(0, 0, 0, 0.5);
                border: 1px solid rgba(255, 255, 255, 0.1);
                padding: 0;
                overflow: hidden;
                position: relative;
                background: #1e293b; /* Ensure proper background */
            }

            @keyframes modalSlideIn {
                from { opacity: 0; transform: translateY(10px) scale(0.98); }
                to { opacity: 1; transform: translateY(0) scale(1); }
            }

            .close-modal-absolute {
                position: absolute;
                top: 1rem;
                right: 1rem;
                background: transparent;
                border: none;
                color: var(--text-muted);
                font-size: 1.5rem;
                cursor: pointer;
                z-index: 10;
                width: 32px;
                height: 32px;
                display: flex;
                align-items: center;
                justify-content: center;
                border-radius: 50%;
                transition: all 0.2s;
            }

            .close-modal-absolute:hover {
                color: var(--text-light);
                background: rgba(255, 255, 255, 0.1);
            }

            .modal-header-centered {
                padding: 2.5rem 2rem 1rem;
                text-align: center;
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: 1.5rem;
            }

            .modal-icon-wrapper {
                width: 72px;
                height: 72px;
                border-radius: 50%;
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 2rem;
                background: rgba(99, 102, 241, 0.1);
                color: var(--primary);
                box-shadow: 0 0 0 8px rgba(99, 102, 241, 0.05);
            }

            .modal-icon-wrapper.danger {
                background: rgba(239, 68, 68, 0.1);
                color: #f1f5f9;
                box-shadow: 0 0 0 8px rgba(239, 68, 68, 0.05);
            }

            .modal-icon-wrapper.success {
                background: rgba(16, 185, 129, 0.1);
                color: var(--success);
                box-shadow: 0 0 0 8px rgba(16, 185, 129, 0.05);
            }

            .modal-header-centered h2 {
                margin: 0;
                font-size: 1.5rem;
                font-weight: 600;
                color: var(--text-light);
                letter-spacing: -0.025em;
            }

            .modal-body-centered {
                padding: 0 2.5rem 2rem;
                text-align: center;
            }

            .modal-body-centered p {
                margin: 0;
                font-size: 1rem;
                line-height: 1.6;
            }

            .modal-footer-centered {
                padding: 1.5rem 2rem;
                background: rgba(15, 23, 42, 0.3);
                display: flex;
                gap: 1rem;
                justify-content: center;
                border-top: 1px solid rgba(255, 255, 255, 0.05);
            }

            .modal-btn-cancel,
            .modal-btn-confirm,
            .modal-btn-ok {
                padding: 0.75rem 1.5rem;
                font-weight: 500;
                border-radius: 8px;
                font-size: 0.95rem;
                transition: all 0.2s;
                flex: 1;
                justify-content: center;
            }

            .single-btn .btn {
                max-width: 200px;
            }

            .modal-btn-cancel:hover {
                background: rgba(255, 255, 255, 0.1);
                color: var(--text-light);
            }

            .modal-btn-confirm {
                box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06);
            }

            .modal-btn-confirm:hover {
                transform: translateY(-1px);
                box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.1), 0 4px 6px -2px rgba(0, 0, 0, 0.05);
            }
        </style>
    `;

    document.body.insertAdjacentHTML('beforeend', modalHTML);
}

function showConfirmModal(message, onConfirm, onCancel, options = {}) {
    initializeModalHTML();

    const modal = document.getElementById('adminConfirmModal');
    const titleEl = document.getElementById('confirmModalTitle');
    const messageEl = document.getElementById('confirmModalMessage');
    const confirmBtn = document.getElementById('confirmModalBtn');
    const cancelBtn = document.getElementById('cancelModalBtn');
    const iconWrapper = document.getElementById('confirmModalIconWrapper');
    const icon = document.getElementById('confirmModalIcon');


    messageEl.textContent = message;

    const confirmText = options.confirmText || 'Confirm';
    const cancelText = options.cancelText || 'Cancel';

    if (options.danger) {
        confirmBtn.innerHTML = confirmText;
        confirmBtn.style.background = 'var(--danger)';
        confirmBtn.style.color = '#fff';
        iconWrapper.classList.add('danger');
        iconWrapper.classList.remove('success');
        icon.className = 'fas fa-trash-alt';
    } else {
        confirmBtn.innerHTML = confirmText;
        confirmBtn.style.background = 'var(--primary)';
        confirmBtn.style.color = '#fff';
        iconWrapper.classList.remove('danger', 'success');
        icon.className = 'fas fa-exclamation-circle';
    }

    cancelBtn.innerHTML = cancelText;

    const newConfirmBtn = confirmBtn.cloneNode(true);
    confirmBtn.parentNode.replaceChild(newConfirmBtn, confirmBtn);

    newConfirmBtn.addEventListener('click', () => {
        closeConfirmModal();
        if (onConfirm) onConfirm();
    });

    const newCancelBtn = cancelBtn.cloneNode(true);
    cancelBtn.parentNode.replaceChild(newCancelBtn, cancelBtn);
    newCancelBtn.addEventListener('click', () => {
        closeConfirmModal();
        if (onCancel) onCancel();
    });

    modal.classList.add('active');
}

function closeConfirmModal() {
    const modal = document.getElementById('adminConfirmModal');
    if (modal) modal.classList.remove('active');
}

function showSuccessModal(message) {
    showNotifyModal(message);
}

function showErrorModal(message, title = 'Error') {
    showNotifyModal(message, title, 'error');
}

function showInfoModal(message, title = 'Information') {
    showNotifyModal(message, title, 'info');
}

function showNotifyModal(message, title, type = 'info') {
    initializeModalHTML();

    const modal = document.getElementById('adminNotifyModal');
    const titleEl = document.getElementById('notifyModalTitle');
    const messageEl = document.getElementById('notifyModalMessage');
    const iconWrapper = document.getElementById('notifyModalIconWrapper');
    const icon = document.getElementById('notifyModalIcon');

    titleEl.textContent = title;
    messageEl.textContent = message;

    iconWrapper.classList.remove('danger', 'success');
    if (type === 'success') {
        titleEl.style.color = 'var(--success)';
        iconWrapper.classList.add('success');
        icon.className = 'fas fa-check-circle';
    } else if (type === 'error') {
        titleEl.style.color = 'var(--danger)';
        iconWrapper.classList.add('danger');
        icon.className = 'fas fa-times-circle';
    } else {
        titleEl.style.color = 'var(--text-light)';
        icon.className = 'fas fa-info-circle';
    }

    modal.classList.add('active');
}

function closeNotifyModal() {
    const modal = document.getElementById('adminNotifyModal');
    if (modal) modal.classList.remove('active');
}

document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
        closeConfirmModal();
        closeNotifyModal();
    }
});

document.addEventListener('click', (e) => {
    if (e.target.id === 'adminConfirmModal') {
        closeConfirmModal();
    }
    if (e.target.id === 'adminNotifyModal') {
        closeNotifyModal();
    }
});
