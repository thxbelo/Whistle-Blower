
        // Password toggle visibility
        document.getElementById('togglePassword').addEventListener('click', function() {
            const password = document.getElementById('password');
            const icon = this.querySelector('i');
            
            if (password.type === 'password') {
                password.type = 'text';
                icon.classList.remove('fa-eye');
                icon.classList.add('fa-eye-slash');
            } else {
                password.type = 'password';
                icon.classList.remove('fa-eye-slash');
                icon.classList.add('fa-eye');
            }
        });

        // Form validation
        document.getElementById('loginForm').addEventListener('submit', function(e) {
            e.preventDefault();
            
            const email = document.getElementById('email').value;
            const password = document.getElementById('password').value;
            const emailError = document.getElementById('email-error');
            const passwordError = document.getElementById('password-error');
            let isValid = true;
            
            // Reset errors
            emailError.style.display = 'none';
            passwordError.style.display = 'none';
            
            // Validate email
            if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
                emailError.style.display = 'block';
                isValid = false;
            }
            
            // Validate password
            if (!password || password.length < 8) {
                passwordError.style.display = 'block';
                isValid = false;
            }
            
            if (isValid) {
                // Simulate login process
                const loginBtn = document.querySelector('.login-btn');
                loginBtn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Authenticating...';
                loginBtn.disabled = true;
                loginBtn.style.background = 'linear-gradient(to right, #95a5a6, #7f8c8d)';
                
                setTimeout(() => {
                    loginBtn.innerHTML = 'Login Securely';
                    loginBtn.disabled = false;
                    loginBtn.style.background = 'linear-gradient(to right, #3498db, #2c3e50)';
                    alert('Login successful! Redirecting to secure dashboard...');
                    // In a real application, you would redirect here
                    // window.location.href = 'dashboard.html';
                }, 2000);
            }
        });

        function handleAnonymousAccess(e) {
            if (e) e.preventDefault();
            const confirmed = confirm('You are about to access the anonymous reporting system. This will generate a unique session ID for tracking your case while maintaining your anonymity. Continue?');
            
            if (confirmed) {
                const sessionId = 'ANON-' + Math.random().toString(36).substr(2, 9).toUpperCase();
                alert(`Anonymous session created.\nSession ID: ${sessionId}\n\nPlease save this ID to check the status of your report later.`);
                // In a real application, you would redirect to the anonymous report page
                // window.location.href = 'anonymous.html?id=' + sessionId;
            }
        }

        function handleForgotPassword(e) {
            e.preventDefault();
            const email = prompt('Please enter your registered email address:');
            if (email) {
                alert(`Password reset instructions have been sent to ${email}. Please check your inbox and spam folder.`);
            }
        }

        function showHelp(e) {
            e.preventDefault();
            alert('Help & Support:\n\n• For technical issues, contact: support@securereport.com\n• For urgent matters, call: 1-800-SECURE-1\n• Live chat available 24/7\n• All support communications are confidential');
        }

        function showSecurity(e) {
            e.preventDefault();
            alert('Security Features:\n\n• 256-bit AES encryption\n• Zero-knowledge architecture\n• Tor network compatibility\n• Automatic data destruction\n• Multi-factor authentication\n• Regular security audits');
        }

        function showPrivacy(e) {
            e.preventDefault();
            alert('Privacy Commitment:\n\n• No IP address logging\n• No tracking cookies\n• Optional anonymous access\n• Encrypted data storage\n• Regular data purging\n• Full GDPR compliance');
        }

        // Add input animations
        document.querySelectorAll('.form-control').forEach(input => {
            input.addEventListener('focus', function() {
                this.parentElement.style.transform = 'scale(1.02)';
            });
            
            input.addEventListener('blur', function() {
                this.parentElement.style.transform = 'scale(1)';
            });
        });
