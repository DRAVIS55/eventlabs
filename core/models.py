from django.db import models
from django.contrib.auth.models import User
import uuid
from django.utils import timezone
from datetime import timedelta
import logging
import hashlib
import secrets

logger = logging.getLogger(__name__)

class UserSession(models.Model):
    """Track active user sessions"""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sessions')
    session_key = models.CharField(max_length=40, unique=True)
    ip_address = models.GenericIPAddressField()
    user_agent = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    last_activity = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['-last_activity']
        indexes = [
            models.Index(fields=['user', 'is_active']),
            models.Index(fields=['session_key']),
        ]
    
    def __str__(self):
        return f"{self.user.username} - {self.created_at}"
    
    @classmethod
    def get_active_session(cls, user, session_key):
        """Get active session for user"""
        try:
            return cls.objects.get(
                user=user,
                session_key=session_key,
                is_active=True
            )
        except cls.DoesNotExist:
            return None
    
    @classmethod
    def end_user_sessions(cls, user):
        """End all active sessions for a user"""
        cls.objects.filter(user=user, is_active=True).update(is_active=False)
    
    def end_session(self):
        """End this specific session"""
        self.is_active = False
        self.save()


class Event(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField()
    date = models.DateTimeField()
    venue = models.CharField(max_length=200)
    total_tickets = models.IntegerField()
    price = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return self.name
    
    @property
    def available_tickets(self):
        return self.total_tickets - self.tickets.filter(
            status__in=['sold', 'reserved']
        ).count()


class TicketSession(models.Model):
    """Track ticket sessions for QR code generation"""
    ticket = models.ForeignKey('Ticket', on_delete=models.CASCADE, related_name='sessions')
    user_session = models.ForeignKey(UserSession, on_delete=models.CASCADE, related_name='ticket_sessions')
    qr_code = models.CharField(max_length=200, unique=True)
    sequence = models.IntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['qr_code']),
            models.Index(fields=['ticket', 'is_active']),
            models.Index(fields=['expires_at']),
        ]
    
    def __str__(self):
        return f"{self.ticket.id} - Session {self.sequence}"
    
    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(minutes=5)
        if not self.qr_code:
            self.generate_qr_code()
        super().save(*args, **kwargs)
    
    def generate_qr_code(self):
        """Generate unique QR code for this session"""
        unique_string = f"{self.ticket.id}-{self.user_session.id}-{self.sequence}-{secrets.token_urlsafe(16)}-{timezone.now().timestamp()}"
        hash_object = hashlib.sha256(unique_string.encode())
        self.qr_code = f"TIX-{hash_object.hexdigest()[:32].upper()}"
        return self.qr_code
    
    def is_valid(self):
        """Check if this ticket session is still valid"""
        return (
            self.is_active and 
            self.user_session.is_active and
            timezone.now() <= self.expires_at
        )
    
    def expire(self):
        """Expire this ticket session"""
        self.is_active = False
        self.save()


class Ticket(models.Model):
    TICKET_STATUS = [
        ('available', 'Available'),
        ('reserved', 'Reserved'),
        ('sold', 'Sold'),
        ('transferred', 'Transferred'),
        ('cancelled', 'Cancelled'),
    ]
    
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='tickets')
    owner = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='tickets')
    current_session = models.ForeignKey(
        UserSession, 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='active_tickets'
    )
    status = models.CharField(max_length=20, choices=TICKET_STATUS, default='available')
    price_paid = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    def __str__(self):
        return f"{self.event.name} - Ticket #{self.id}"
    
    def create_session_qr(self, user_session):
        """Create a new session-based QR code"""
        # End any existing active sessions for this ticket
        TicketSession.objects.filter(
            ticket=self,
            is_active=True
        ).update(is_active=False)
        
        # Get the next sequence number
        last_session = TicketSession.objects.filter(ticket=self).order_by('-sequence').first()
        next_sequence = (last_session.sequence + 1) if last_session else 1
        
        # Create new session
        ticket_session = TicketSession.objects.create(
            ticket=self,
            user_session=user_session,
            sequence=next_sequence
        )
        
        # Update ticket's current session
        self.current_session = user_session
        self.save()
        
        return ticket_session
    
    def get_active_qr(self, user_session):
        """Get active QR code for this session if exists"""
        try:
            ticket_session = TicketSession.objects.get(
                ticket=self,
                user_session=user_session,
                is_active=True
            )
            if ticket_session.is_valid():
                return ticket_session
            else:
                ticket_session.expire()
                return None
        except TicketSession.DoesNotExist:
            return None
    
    def validate_qr(self, qr_code, user_session=None):
        """
        Validate a QR code for this ticket
        Returns (is_valid, message, ticket_session)
        """
        try:
            ticket_session = TicketSession.objects.get(
                ticket=self,
                qr_code=qr_code,
                is_active=True
            )
            
            # Check if session is valid
            if not ticket_session.is_valid():
                ticket_session.expire()
                return False, "QR code has expired", None
            
            # If user session provided, verify it matches
            if user_session and ticket_session.user_session.id != user_session.id:
                return False, "QR code belongs to different session", None
            
            return True, "Valid QR code", ticket_session
            
        except TicketSession.DoesNotExist:
            return False, "Invalid QR code", None


class TicketTransfer(models.Model):
    TRANSFER_STATUS = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('expired', 'Expired'),
    ]
    
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='transfers')
    from_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='transfers_sent')
    to_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='transfers_received')
    status = models.CharField(max_length=20, choices=TRANSFER_STATUS, default='pending')
    transfer_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    
    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(hours=24)
        super().save(*args, **kwargs)


class Squad(models.Model):
    name = models.CharField(max_length=100)
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='squads')
    members = models.ManyToManyField(User, through='SquadMembership')
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.name} - {self.event.name}"


class SquadMembership(models.Model):
    squad = models.ForeignKey(Squad, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    ticket = models.OneToOneField(Ticket, on_delete=models.SET_NULL, null=True, blank=True)
    joined_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        unique_together = ['squad', 'user']


class BotDetection(models.Model):
    ip_address = models.GenericIPAddressField()
    user_agent = models.TextField()
    request_count = models.IntegerField(default=1)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True)
    is_blocked = models.BooleanField(default=False)
    
    class Meta:
        unique_together = ['ip_address', 'user_agent']


import random
from django.urls import reverse

class QRVerification(models.Model):
    """Track QR code verification challenges"""
    ticket_session = models.ForeignKey(TicketSession, on_delete=models.CASCADE, related_name='verifications')
    challenge_numbers = models.CharField(max_length=10)  # Stored as comma-separated numbers
    correct_number = models.IntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    is_verified = models.BooleanField(default=False)
    verified_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        indexes = [
            models.Index(fields=['ticket_session', 'is_verified']),
            models.Index(fields=['expires_at']),
        ]
    
    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(minutes=2)  # Challenge expires in 2 minutes
        if not self.challenge_numbers:
            # Generate 3 random numbers
            numbers = random.sample(range(10), 3)
            self.correct_number = random.choice(numbers)
            self.challenge_numbers = ','.join(map(str, numbers))
        super().save(*args, **kwargs)
    
    def is_valid(self):
        """Check if verification challenge is still valid"""
        return not self.is_verified and timezone.now() <= self.expires_at
    
    def verify(self, selected_number):
        """Verify the selected number"""
        if not self.is_valid():
            return False, "Challenge expired"
        
        if int(selected_number) == self.correct_number:
            self.is_verified = True
            self.verified_at = timezone.now()
            self.save()
            return True, "Verification successful"
        
        return False, "Incorrect number"